import os
import subprocess
import sys
from pathlib import Path

from cffi import FFI

HERE = Path(__file__).resolve().parent


def _dep(env, name):
    """The checkout named by env, else the copy an sdist carries, else a sibling checkout."""
    if env in os.environ:
        return Path(os.environ[env])
    vendored = HERE / "third_party" / name
    return vendored if vendored.is_dir() else HERE.parent / name


SN = _dep("SHIELDNET_DIR", "libshieldnet")
SNC = _dep("SHIELDNET_CLIENT_DIR", "libshieldnet-client")

if not (SN / "include/shieldnet/sn_device.h").is_file():
    sys.exit(f"pyshieldnet: {SN / 'include/shieldnet/sn_device.h'} not found; check out libshieldnet next to pyshieldnet or set SHIELDNET_DIR")
if not (SNC / "include/shieldnet_client.h").is_file():
    sys.exit(f"pyshieldnet: {SNC / 'include/shieldnet_client.h'} not found; check out libshieldnet-client next to pyshieldnet or set SHIELDNET_CLIENT_DIR")

SNC_SOURCES = ["src/snc.c", "src/plat_posix.c", "src/disc.c"]
CLIENT_SOURCES = [
    "src/sn_wire.c", "src/sn_kdf.c", "src/sn_source.c", "src/sn_replay.c", "src/sn_demux.c",
    "src/sn_client_wire.c", "src/sn_client_session.c", "src/sn_client.c", "src/sn_app_frame.c",
    "src/protocol.c", "src/crypto.c", "src/decompress.c",
]
DEVICE_SOURCES = [
    "src/sn_device.c", "src/sn_session.c", "src/sn_agent.c", "src/sn_agent_dispatch.c",
    "src/frame.c", "src/command.c",
]
VENDOR_SOURCES = ["vendor/ikcp.c", "vendor/lz4.c"]
PORT_SOURCES = ["port/shieldnet_os_posix.c"]
SN_INCLUDE_DIRS = ["include", "include/shieldnet", "port", "vendor"]

# setuptools rejects absolute source paths, and relative paths that leave the project
# directory make the compiler write objects outside the build tree. Compile through
# symlinks to the two checkouts inside the project directory instead.
LINKS = HERE / ".deps"
LINKS.mkdir(exist_ok=True)
for _name, _target in (("sn", SN), ("snc", SNC)):
    _link = LINKS / _name
    if _link.is_symlink() and Path(os.readlink(_link)) != _target.resolve():
        _link.unlink()
    if not _link.is_symlink():
        _link.symlink_to(_target.resolve())

sources = ["csrc/sndev_host.c"] + [f".deps/snc/{s}" for s in SNC_SOURCES] + [
    f".deps/sn/{s}" for s in CLIENT_SOURCES + DEVICE_SOURCES + VENDOR_SOURCES + PORT_SOURCES
]

_env = dict(os.environ)
_env["PKG_CONFIG_PATH"] = ":".join(
    p for p in (_env.get("PKG_CONFIG_PATH", ""), str(Path.home() / ".local/lib/pkgconfig")) if p
)


def _pkg_config(*args):
    return subprocess.run(
        ["pkg-config", *args, "libsodium"], env=_env, check=True, capture_output=True, text=True
    ).stdout.split()


try:
    _pkg_config("--atleast-version=1.0.19")
except (subprocess.CalledProcessError, FileNotFoundError):
    sys.exit("pyshieldnet: libsodium >= 1.0.19 not found via pkg-config (see README)")

sodium_inc = [f[2:] for f in _pkg_config("--cflags-only-I")]
sodium_libdirs = [f[2:] for f in _pkg_config("--libs-only-L")]
sodium_libs = [f[2:] for f in _pkg_config("--libs-only-l")]

SODIUM_MODE = os.environ.get("PYSHIELDNET_SODIUM", "static")
if SODIUM_MODE not in ("static", "shared"):
    sys.exit("pyshieldnet: PYSHIELDNET_SODIUM must be static or shared")
STATIC = SODIUM_MODE == "static"
if STATIC:
    _libdir = _pkg_config("--variable=libdir")
    if not _libdir:
        sys.exit("pyshieldnet: pkg-config gave no libdir for libsodium")
    archive = Path(_libdir[0]) / "libsodium.a"
    if not archive.exists():
        sys.exit(f"pyshieldnet: {archive} not found; run ci/build-libsodium.sh, install your distro's static libsodium package (it must be PIC or PIE), or set PYSHIELDNET_SODIUM=shared")

include_dirs = (
    [str(SNC / "include"), str(SNC / "vendor/mdns")]
    + [str(SN / d) for d in SN_INCLUDE_DIRS]
    + sodium_inc
    + [str(HERE / "csrc"), str(SNC / "src")]
)

MAP = HERE / "csrc" / "native.map"
depends = {str(HERE / "build_ffi.py"), str(MAP)}
for d in include_dirs:
    depends.update(str(p) for p in Path(d).glob("*.h"))
if STATIC:
    depends.add(str(archive))
depends = sorted(depends)

preamble = f"""/* sodium={':'.join(sodium_libdirs)} mode={SODIUM_MODE} archive={archive if STATIC else ''} sn={SN} snc={SNC} */
#include "shieldnet_client.h"
#include <sodium.h>
#include "shieldnet/sn_kdf.h"
#include "shieldnet/crypto.h"
#include "sndev_host.h"
#define PYSHIELDNET_SODIUM_STATIC {1 if STATIC else 0}
"""

ffibuilder = FFI()
ffibuilder.set_source(
    "pyshieldnet._native",
    preamble,
    sources=sources,
    include_dirs=include_dirs,
    define_macros=[
        ("SNC_STATIC", None),
        ("SNC_BUILDING", None),
        ("CONFIG_SLED_PTS", "1"),
    ],
    extra_compile_args=["-std=gnu11", "-fvisibility=hidden"],
    extra_link_args=[f"-Wl,--version-script={MAP}"] + (["-pthread"] if STATIC else []),
    extra_objects=[str(archive)] if STATIC else [],
    libraries=["pthread"] if STATIC else sodium_libs + ["pthread"],
    library_dirs=[] if STATIC else sodium_libdirs,
    runtime_library_dirs=[] if STATIC else sodium_libdirs,
    depends=depends,
)

CDEF = """
#define PYSHIELDNET_SODIUM_STATIC ...
#define SNC_VERSION_MAJOR ...
#define SNC_VERSION_MINOR ...
#define SNC_VERSION_PATCH ...

#define SNC_OK ...
#define SNC_EARG ...
#define SNC_ENOMEM ...
#define SNC_EIO ...
#define SNC_ETIMEOUT ...
#define SNC_EADMISSION ...
#define SNC_ESESSION_DEAD ...
#define SNC_ENOT_CONNECTED ...
#define SNC_EBUSY ...
#define SNC_ETOO_LARGE ...
#define SNC_EDESYNC ...
#define SNC_EDEVICE ...
#define SNC_EPROTO ...
#define SNC_EDEADLK ...
#define SNC_ENOTSUP ...
#define SNC_ENOTIMPL ...

#define SNC_PAD ...
#define SNC_COMPRESS ...
#define SNC_NO_REPLY ...
#define SNC_CONNECT_SAME_HOST ...
#define SNC_EV_SESSION_DEAD ...
#define SNC_EV_CLOSED ...

#define SNC_END_NONE ...
#define SNC_END_LIVENESS ...
#define SNC_END_DESYNC ...
#define SNC_END_BROKEN ...
#define SNC_END_SEQ_EXHAUSTED ...
#define SNC_END_INTERNAL ...

#define SNC_ACK_DETAIL_MAX 256
#define SNC_MAX_TYPED_REPLY ...
#define SNC_DISCOVER_SERVICES_MAX ...

typedef struct snc_ctx snc_ctx;
typedef struct snc_device snc_device;

typedef struct snc_ctx_opts {
    size_t struct_size;
    ...;
} snc_ctx_opts;

typedef struct snc_connect_opts {
    size_t      struct_size;
    const char *addr;
    uint16_t    port;
    uint8_t     device_id[8];
    uint8_t     psk[32];
    uint32_t    timeout_ms;
    uint32_t    flags;
    ...;
} snc_connect_opts;

typedef struct snc_found {
    char     instance[64];
    char     host[256];
    char     addr[16];
    uint16_t port;
    char     service[32];
    char     label[64];
    char     caps[256];
    char     ifname[64];
    ...;
} snc_found;

typedef struct snc_device_info {
    size_t   struct_size;
    uint32_t envelope;
    uint16_t strips;
    uint16_t leds;
    uint8_t  bpp;
    char     caps[256];
    uint8_t  has_pixel;
    uint8_t  has_pts;
    uint8_t  caps_truncated;
    ...;
} snc_device_info;

typedef struct snc_status {
    size_t   struct_size;
    uint64_t frame_count;
    uint64_t command_count;
    uint64_t pixel_frames_dropped;
    uint32_t led_refresh_errors;
    uint8_t  mode;
    uint8_t  connected;
    uint8_t  output_enabled;
    uint8_t  reserved0;
    uint8_t  ext[44];
    uint8_t  brightness;
    uint8_t  target_fps;
    ...;
} snc_status;

typedef struct snc_ack {
    size_t   struct_size;
    uint8_t  orig_kind;
    uint8_t  status;
    uint64_t orig_message_num;
    uint16_t detail_len;
    uint8_t  detail[SNC_ACK_DETAIL_MAX];
    ...;
} snc_ack;

typedef void (*snc_found_fn)(void *ud, const snc_found *f);
typedef void (*snc_event_fn)(void *ud, snc_device *d, int event, int reason);
typedef void (*snc_reply_fn)(void *ud, uint8_t kind, const uint8_t *body, size_t len);

extern "Python" void _py_found(void *, const snc_found *);
extern "Python" void _py_event(void *, snc_device *, int, int);
extern "Python" void _py_reply(void *, uint8_t, const uint8_t *, size_t);

const char *snc_version(void);
const char *snc_strerror(int err);

snc_ctx *snc_ctx_new(const snc_ctx_opts *opts);
void snc_ctx_free(snc_ctx *ctx);

int snc_discover(snc_ctx *ctx, uint32_t timeout_ms, snc_found_fn cb, void *ud);
int snc_discover_services(snc_ctx *ctx, const char *const *services, size_t count,
                          uint32_t timeout_ms, snc_found_fn cb, void *ud);

int  snc_connect(snc_ctx *ctx, const snc_connect_opts *opts, snc_device **out);
int  snc_device_id(const snc_device *dev, uint8_t out[8]);
int  snc_device_id_from_instance(const char *instance, uint8_t out[8]);
int  snc_reconnect(snc_device *dev, uint32_t timeout_ms);
void snc_close(snc_device *dev);
int  snc_set_event_cb(snc_device *dev, snc_event_fn cb, void *ud);

int snc_ping(snc_device *dev, uint32_t timeout_ms);
int snc_get_device_info(snc_device *dev, snc_device_info *out, uint32_t timeout_ms);
int snc_get_device_info_raw(snc_device *dev, uint8_t *buf, size_t cap, size_t *len);
int snc_get_status(snc_device *dev, snc_status *out, uint32_t timeout_ms);
int snc_get_mode(snc_device *dev, uint8_t *mode, uint8_t *output_enabled, uint32_t timeout_ms);
int snc_has_capability(snc_device *dev, const char *name);

int snc_set_brightness(snc_device *dev, uint8_t value, snc_ack *ack, uint32_t timeout_ms);
int snc_set_fps(snc_device *dev, uint8_t fps, snc_ack *ack, uint32_t timeout_ms);
int snc_set_mode(snc_device *dev, uint8_t wire_mode, snc_ack *ack, uint32_t timeout_ms);
int snc_power_on(snc_device *dev, snc_ack *ack, uint32_t timeout_ms);
int snc_power_off(snc_device *dev, snc_ack *ack, uint32_t timeout_ms);
int snc_set_ntp_server(snc_device *dev, uint8_t addr_type, const uint8_t *addr, uint8_t addr_len,
                       uint16_t port);

int snc_push_frame(snc_device *dev, uint64_t frame_no, const uint8_t *px, size_t len,
                   int64_t not_before_ns, int64_t not_after_ns);
int snc_frame_max_len(snc_device *dev, size_t *max_len);
int snc_frame_busy(snc_device *dev);
int snc_frame_times(snc_ctx *ctx, int64_t lead_ns, int64_t window_ns, int64_t *not_before_ns,
                    int64_t *not_after_ns);

int snc_request(snc_device *dev, uint8_t kind, const uint8_t *body, size_t len, uint32_t flags,
                uint8_t expect_kind, snc_reply_fn on_typed, void *ud, snc_ack *ack,
                uint32_t timeout_ms);

void sodium_memzero(void *, const size_t);
int sodium_init(void);

#define CRYPTO_KEY_SIZE 32
#define CRYPTO_NONCE_SIZE 24

void sn_derive_kdev(const uint8_t *psk, const uint8_t *device_id, uint8_t *k_dev_out);
int sn_provision_kdev(uint8_t *psk, const uint8_t *device_id, uint8_t *k_dev_out);
int crypto_encrypt(const uint8_t *key, const uint8_t *nonce,
                   const uint8_t *plaintext, size_t plaintext_len,
                   const uint8_t *aad, size_t aad_len,
                   uint8_t *out_buf, size_t *out_len);
int crypto_decrypt(const uint8_t *key, const uint8_t *nonce,
                   const uint8_t *ciphertext, size_t ciphertext_len,
                   const uint8_t *aad, size_t aad_len,
                   uint8_t *out_buf, size_t *out_len);

#define SLED_PIXEL_WIRE_BPP ...

typedef struct {
    uint16_t num_strips;
    uint16_t leds_per_strip;
    uint8_t  led_bpp;
    uint32_t max_payload;
    ...;
} shieldnet_device_geometry_t;

typedef struct {
    uint8_t        addr_type;
    uint8_t        addr_len;
    uint16_t       port;
    const uint8_t *addr;
    ...;
} shieldnet_ntp_server_req_t;

typedef enum {
    SHIELDNET_EVT_FRAME_ERROR = 2,
    SHIELDNET_EVT_COMMAND_ERROR = 3,
} shieldnet_device_event_t;

typedef struct {
    uint64_t frame_count;
    uint64_t command_count;
    uint64_t pixel_frames_dropped;
    uint32_t led_refresh_errors;
    uint8_t  mode;
    _Bool    connected;
    _Bool    output_enabled;
    uint8_t  brightness;
    uint8_t  target_fps;
    ...;
} shieldnet_device_status_t;

typedef struct {
    int snd_wnd;
    int rcv_wnd;
    int nodelay;
    int interval;
    int resend;
    int nc;
} sn_kcp_tuning;

typedef struct sndev_host sndev_host;

typedef struct {
    uint8_t  bind_ip[4];
    uint16_t port;
    uint8_t  device_id[8];
    uint8_t  k_dev[32];
    int      source_check;
    int      pixel, pts;
    shieldnet_device_geometry_t geometry;
    sn_kcp_tuning tuning;
    void    *py;
    ...;
} sndev_config;

sndev_host *sndev_start(sndev_config *cfg, uint16_t *bound_port);
int         sndev_stop(sndev_host *h);
size_t      sndev_local_ipv4(uint8_t (*out)[4], size_t cap);

extern "Python+C" void _py_dev_set_brightness(void *py, uint8_t value);
extern "Python+C" void _py_dev_set_fps(void *py, uint8_t fps);
extern "Python+C" int  _py_dev_set_mode(void *py, uint8_t wire_mode);
extern "Python+C" int  _py_dev_set_output_enabled(void *py, _Bool enabled);
extern "Python+C" _Bool _py_dev_publish_pixel_frame(void *py, const uint8_t *pixels, int num_pixels);
extern "Python+C" _Bool _py_dev_publish_pixel_frame_at(void *py, const uint8_t *pixels, int num_pixels,
                                                       int64_t frame_number,
                                                       int64_t not_before_ns, int64_t not_after_ns);
extern "Python+C" void _py_dev_set_ntp_server(void *py, const shieldnet_ntp_server_req_t *req);
extern "Python+C" void _py_dev_note_frame_dropped(void *py);
extern "Python+C" void _py_dev_get_status(void *py, shieldnet_device_status_t *out);
extern "Python+C" void _py_dev_emit_event(void *py, shieldnet_device_event_t ev, uint8_t arg);
"""

ffibuilder.cdef(CDEF)

if __name__ == "__main__":
    sys.exit("pyshieldnet: build with pip or uv (see README)")
