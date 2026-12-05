/* SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "shieldnet/pixel_frame_policy.h"
#include "shieldnet/sn_device.h"
#include "shieldnet_device.h"

typedef struct sndev_host sndev_host;

typedef struct {
    uint8_t  bind_ip[4];      /* network order; one interface address (sn_device.h:220) */
    uint16_t port;            /* 0: ephemeral */
    uint8_t  device_id[8];
    uint8_t  k_dev[32];       /* sndev_start wipes it on every path */
    int      source_check;    /* 1: enforce §4.3 against plat_local_prefixes(); 0: off */
    int      pixel, pts;      /* op groups; pts requires pixel */
    shieldnet_device_geometry_t geometry;  /* fixed for the emulator's life */
    sn_kcp_tuning tuning;     /* filled by Python; never zero */
    void    *py;              /* the Python handle, passed to every trampoline */
} sndev_config;

sndev_host *sndev_start(sndev_config *cfg, uint16_t *bound_port);  /* NULL on failure */
int         sndev_stop(sndev_host *h);   /* 0 stopped (NULL: no-op, 0); -1 refused:
                                            called from the host's own rx or agent thread */
size_t      sndev_local_ipv4(uint8_t (*out)[4], size_t cap);  /* non-127 v4 addresses */

/* Implemented by the Python extension (cffi "Python+C"); one per forwarded op. */
void _py_dev_set_brightness(void *py, uint8_t value);
void _py_dev_set_fps(void *py, uint8_t fps);
int  _py_dev_set_mode(void *py, uint8_t wire_mode);
int  _py_dev_set_output_enabled(void *py, bool enabled);
bool _py_dev_publish_pixel_frame(void *py, const uint8_t *pixels, int num_pixels);
bool _py_dev_publish_pixel_frame_at(void *py, const uint8_t *pixels, int num_pixels,
                                    int64_t frame_number, int64_t not_before_ns,
                                    int64_t not_after_ns);
void _py_dev_set_ntp_server(void *py, const shieldnet_ntp_server_req_t *req);
void _py_dev_note_frame_dropped(void *py);
void _py_dev_get_status(void *py, shieldnet_device_status_t *out);
void _py_dev_emit_event(void *py, shieldnet_device_event_t ev, uint8_t arg);
