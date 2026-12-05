/* SPDX-License-Identifier: Apache-2.0 */
/* A libshieldnet device whose ops are Python. Modelled on libshieldnet-client's
 * test/fake_device.c (the same threads and admission); the agent binding follows
 * libshieldnet's examples/led_device.c. */
#include "sndev_host.h"

#include "plat.h"
#include "shieldnet/sn_agent_dispatch.h"
#include "shieldnet/sn_demux.h"
#include "shieldnet/sn_kdf.h"
#include "shieldnet_os.h"

#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sodium.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#define HOST_BUF 33024 /* at least SN_CS_MSG_MAX + 64 */

struct sndev_host {
    int           fd;
    uint16_t      port;
    sndev_config  cfg;
    sn_device     dev;
    sn_prefix    *local;
    size_t        n_local;
    sn_agent      ag;
    int           bound;       /* agent thread only */
    shieldnet_device_ops_t ops;
    uint8_t       raw[HOST_BUF], dec[HOST_BUF], decomp[HOST_BUF], enc[HOST_BUF];
    uint8_t       scratch[1100];
    pthread_t     rx_th, agent_th;
    int           rx_started, agent_started;
    atomic_int    stop;
    pthread_mutex_t mu;
    int           want_bind;   /* a promotion happened; under mu */
};

static uint32_t now32(void) { return shieldnet_os_now_ms(); }

/* Seal-and-send sink: the datagram goes to the primary's canonical_source. */
static void host_send_to(void *ctx, const uint8_t *buf, size_t len, const uint8_t dst[18])
{
    sndev_host *h = ctx;
    struct sockaddr_in to;
    memset(&to, 0, sizeof to);
    to.sin_family = AF_INET;
    memcpy(&to.sin_addr.s_addr, dst + 12, 4);
    to.sin_port = htons((uint16_t)((dst[16] << 8) | dst[17]));
    (void)sendto(h->fd, buf, len, 0, (struct sockaddr *)&to, sizeof to);
}

/* Served in C: no Python round trip. */
static void op_get_geometry(void *ctx, shieldnet_device_geometry_t *out)
{
    *out = ((sndev_host *)ctx)->cfg.geometry;
}

static void op_get_tx_scratch(void *ctx, uint8_t **buf, size_t *cap)
{
    sndev_host *h = ctx;
    *buf = h->scratch;
    *cap = sizeof h->scratch;
}

static int op_send_response(void *ctx, uint8_t kind, const uint8_t *body, size_t len)
{
    sndev_host *h = ctx;
    return sn_agent_respond(&h->ag, now32(), kind, body, len);
}

/* Forwarded to Python. */
#define PY(h) (((sndev_host *)(h))->cfg.py)

static void op_set_brightness(void *c, uint8_t v) { _py_dev_set_brightness(PY(c), v); }
static void op_set_fps(void *c, uint8_t v) { _py_dev_set_fps(PY(c), v); }
static int op_set_mode(void *c, uint8_t m) { return _py_dev_set_mode(PY(c), m); }
static int op_set_output_enabled(void *c, bool e) { return _py_dev_set_output_enabled(PY(c), e); }
static bool op_publish(void *c, const uint8_t *p, int n)
{ return _py_dev_publish_pixel_frame(PY(c), p, n); }
static bool op_publish_at(void *c, const uint8_t *p, int n, int64_t fn, int64_t nb, int64_t na)
{ return _py_dev_publish_pixel_frame_at(PY(c), p, n, fn, nb, na); }
static void op_set_ntp_server(void *c, const shieldnet_ntp_server_req_t *r)
{ _py_dev_set_ntp_server(PY(c), r); }
static void op_note_frame_dropped(void *c) { _py_dev_note_frame_dropped(PY(c)); }
static void op_get_status(void *c, shieldnet_device_status_t *out) { _py_dev_get_status(PY(c), out); }
static void op_emit_event(void *c, shieldnet_device_event_t e, uint8_t s)
{ _py_dev_emit_event(PY(c), e, s); }

static void *rx_main(void *p)
{
    sndev_host *h = p;
    uint8_t buf[2048];
    uint32_t last_tick = 0;
    while (!atomic_load(&h->stop)) {
        struct sockaddr_in from;
        socklen_t fl = sizeof from;
        ssize_t n = recvfrom(h->fd, buf, sizeof buf, 0, (struct sockaddr *)&from, &fl);
        /* The device's own maintenance tick, here rather than sn_device_start_tick, which
         * is one per process and so cannot serve two devices. */
        uint32_t t = now32();
        if (t - last_tick >= 15) {
            last_tick = t;
            sn_device_tick(&h->dev, t, shieldnet_os_now_ms64());
        }
        if (n <= 0) continue;
        uint8_t a16[16] = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xff };
        memcpy(a16 + 12, &from.sin_addr.s_addr, 4);
        uint16_t port = ntohs(from.sin_port);
        uint64_t now = shieldnet_os_now_ms64();
        switch (sn_classify_datagram(SN_ROLE_DEVICE, buf, (size_t)n)) {
        case SN_CLASS_INIT: {
            uint8_t out[SN_RETRY_LEN];
            if (sn_handle_init(&h->dev, buf, (size_t)n, a16, port, now, out) == SN_RETRY_LEN)
                sendto(h->fd, out, SN_RETRY_LEN, 0, (struct sockaddr *)&from, fl);
            break;
        }
        case SN_CLASS_FINISH: {
            uint8_t out[SN_ADMIT_LEN];
            if (sn_handle_finish(&h->dev, buf, (size_t)n, a16, port, now, out) == SN_ADMIT_LEN)
                sendto(h->fd, out, SN_ADMIT_LEN, 0, (struct sockaddr *)&from, fl);
            break;
        }
        case SN_CLASS_ENVELOPE:
            if (sn_handle_envelope(&h->dev, buf, (size_t)n, a16, port, now) == SN_ENV_PROMOTED) {
                pthread_mutex_lock(&h->mu);
                h->want_bind = 1;
                pthread_mutex_unlock(&h->mu);
            }
            break;
        default:
            break;
        }
    }
    return NULL;
}

/* Binds an agent to each new primary, once, and steps it until that session ends, as the
 * firmware's agent task binds. A step error other than SN_AGENT_REFUSED ends the agent and
 * waits for the next promotion. Binding anywhere else races the promotion: an agent bound
 * to the new session before want_bind is seen would then be ended by the rebind below. A
 * second promotion that lands after want_bind is read but before sn_agent_init is the one
 * bound; its want_bind then finds the agent on the current session and leaves it. */
static void *agent_main(void *p)
{
    sndev_host *h = p;
    while (!atomic_load(&h->stop)) {
        pthread_mutex_lock(&h->mu);
        int rebind = h->want_bind;
        h->want_bind = 0;
        pthread_mutex_unlock(&h->mu);
        if (rebind && !sn_device_session_active(&h->dev, h->ag.io_st.gen)) {
            if (h->bound) sn_agent_end(&h->ag);
            h->bound = sn_agent_init(&h->ag, &h->dev, &h->ops, h->raw, sizeof h->raw, h->dec,
                                     sizeof h->dec, h->decomp, sizeof h->decomp, h->enc,
                                     sizeof h->enc) == 0;
        }
        if (!h->bound) {
            shieldnet_os_sleep_ms(2);
            continue;
        }
        int src = sn_agent_step(&h->ag, now32(), 20);
        /* SN_AGENT_REFUSED: nothing of the response reached the stream, which is still
         * aligned (sn_agent_dispatch.h): keep stepping. */
        if (src < 0 && src != SN_AGENT_REFUSED) {
            sn_agent_end(&h->ag);
            h->bound = 0;
        }
    }
    if (h->bound) sn_agent_end(&h->ag);
    return NULL;
}

static void host_free(sndev_host *h)
{
    free(h->local);
    sodium_memzero(h, sizeof *h);
    free(h);
}

static sndev_host *start_impl(sndev_config *cfg, uint16_t *bound_port)
{
    if (cfg->pts && !cfg->pixel) {
        errno = EINVAL;
        return NULL;
    }
    sndev_host *h = calloc(1, sizeof *h);
    if (!h) return NULL;
    h->cfg = *cfg;
    h->fd = -1;
    pthread_mutex_init(&h->mu, NULL);

    h->local = plat_local_prefixes(&h->n_local);
    if (!h->local) {
        pthread_mutex_destroy(&h->mu);
        sodium_memzero(h->cfg.k_dev, sizeof h->cfg.k_dev);
        host_free(h);
        errno = EIO;
        return NULL;
    }

    uint8_t cookie[32], epoch[8];
    randombytes_buf(cookie, sizeof cookie);
    randombytes_buf(epoch, sizeof epoch);
    epoch[0] = 0;
    int irc = sn_device_init_kdev(&h->dev, cfg->k_dev, cfg->device_id, cookie, epoch, h->local,
                                  h->n_local, shieldnet_os_now_ms64());
    sodium_memzero(cfg->k_dev, sizeof cfg->k_dev);
    sodium_memzero(h->cfg.k_dev, sizeof h->cfg.k_dev);
    sodium_memzero(cookie, sizeof cookie);
    if (irc != 0) {
        pthread_mutex_destroy(&h->mu);
        host_free(h);
        errno = EINVAL;
        return NULL;
    }
    if (sn_device_locks_init(&h->dev) != 0) {
        sn_device_wipe(&h->dev);
        sn_device_locks_free(&h->dev);
        pthread_mutex_destroy(&h->mu);
        host_free(h);
        errno = ENOMEM;
        return NULL;
    }
    sn_device_set_tuning(&h->dev, cfg->tuning);
    sn_device_set_source_check(&h->dev, cfg->source_check);

    h->ops.ctx = h;
    h->ops.get_geometry = op_get_geometry;
    h->ops.get_status = op_get_status;
    h->ops.emit_event = op_emit_event;
    h->ops.get_tx_scratch = op_get_tx_scratch;
    h->ops.send_response = op_send_response;
    h->ops.note_frame_dropped = op_note_frame_dropped;
    h->ops.set_brightness = op_set_brightness;
    h->ops.set_fps = op_set_fps;
    h->ops.set_mode = op_set_mode;
    h->ops.set_output_enabled = op_set_output_enabled;
    h->ops.set_ntp_server = op_set_ntp_server;
    if (cfg->pixel) {
        if (cfg->pts) h->ops.publish_pixel_frame_at = op_publish_at;
        else h->ops.publish_pixel_frame = op_publish;
    }

    struct sockaddr_in sa;
    memset(&sa, 0, sizeof sa);
    sa.sin_family = AF_INET;
    memcpy(&sa.sin_addr, cfg->bind_ip, 4);
    sa.sin_port = htons(cfg->port);
    struct timeval tv = { 0, 10000 };
    socklen_t sl = sizeof sa;
    /* Path MTU is fixed at WIRE_MTU (libshieldnet README, "ICMP"): an oversized
     * datagram fails with EMSGSIZE rather than being fragmented. */
    int pmtu = IP_PMTUDISC_PROBE;
    h->fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (h->fd < 0 || setsockopt(h->fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv) != 0 ||
        setsockopt(h->fd, IPPROTO_IP, IP_MTU_DISCOVER, &pmtu, sizeof pmtu) != 0 ||
        bind(h->fd, (struct sockaddr *)&sa, sizeof sa) != 0 ||
        getsockname(h->fd, (struct sockaddr *)&sa, &sl) != 0)
        goto fail;
    h->port = ntohs(sa.sin_port);
    sn_device_set_send_to(&h->dev, host_send_to, h);
    if (pthread_create(&h->rx_th, NULL, rx_main, h) != 0) goto fail;
    h->rx_started = 1;
    if (pthread_create(&h->agent_th, NULL, agent_main, h) != 0) goto fail;
    h->agent_started = 1;
    *bound_port = h->port;
    return h;

fail: {
    int saved = errno;
    atomic_store(&h->stop, 1);
    if (h->rx_started) pthread_join(h->rx_th, NULL);
    sn_device_release_primary(&h->dev);
    sn_device_wipe(&h->dev);
    sn_device_locks_free(&h->dev);
    if (h->fd >= 0) close(h->fd);
    pthread_mutex_destroy(&h->mu);
    host_free(h);
    errno = saved;
    return NULL;
}
}

sndev_host *sndev_start(sndev_config *cfg, uint16_t *bound_port)
{
    sndev_host *h = start_impl(cfg, bound_port);
    sodium_memzero(cfg->k_dev, sizeof cfg->k_dev);
    return h;
}

int sndev_stop(sndev_host *h)
{
    if (!h) return 0;
    pthread_t self = pthread_self();
    if ((h->rx_started && pthread_equal(self, h->rx_th)) ||
        (h->agent_started && pthread_equal(self, h->agent_th)))
        return -1;
    atomic_store(&h->stop, 1);
    pthread_join(h->rx_th, NULL);
    /* Wakes an agent waiting mid-frame (sn_session.c posts data_ready): sn_agent never
     * checks the stop flag, and the mid-frame budget is 10 s. */
    sn_device_end_primary(&h->dev, sn_device_current_gen(&h->dev));
    pthread_join(h->agent_th, NULL);
    sn_device_release_primary(&h->dev);
    sn_device_wipe(&h->dev);
    sn_device_locks_free(&h->dev);
    close(h->fd);
    pthread_mutex_destroy(&h->mu);
    host_free(h);
    return 0;
}

size_t sndev_local_ipv4(uint8_t (*out)[4], size_t cap)
{
    size_t n = 0, total = 0;
    sn_prefix *p = plat_local_prefixes(&n);
    if (!p) return 0;
    for (size_t i = 0; i < n; i++) {
        if (!p[i].is_v4 || p[i].a16[12] == 127) continue;
        if (total < cap) memcpy(out[total], p[i].a16 + 12, 4);
        total++;
    }
    free(p);
    return total < cap ? total : cap;
}
