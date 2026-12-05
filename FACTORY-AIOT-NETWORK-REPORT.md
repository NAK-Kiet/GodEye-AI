# Factory-AIoT network stability report

## Final 30-minute High-quality endurance test

**Result: failed. Streaming integration remains unvalidated.** The measured window was December 2, 2026, 03:53:16.404–04:23:16.404 UTC (10:53:16.404–11:23:16.404 ICT). The existing publishers and established High player selections were carried into the run. Both widgets displayed HD and Live at the start. Captured WHEP requests used the original paths, and retained Chrome receiver statistics showed camera at 1280×720 and radar at 640×480. The configured publishing targets were 24 FPS and 15 FPS respectively.

Both publishers remained under observation throughout the window. Camera reconnected twice and radar three times. Chrome observed freezes and captured 11 new successful WHEP POSTs during the run, five for camera and six for radar. Both widgets showed Live at the five- and ten-minute visual checks and again after the observation window. The peer changes and freezes establish interruptions between those checks. The browser automation timed out during the 15-minute checkpoint. The final WebRTC dump retained only the then-current peers, which leaves gaps in the decoded-frame record.

### Five-minute results

All times are UTC. RTSP cells show observed FFmpeg frame increments, FFmpeg reported FPS at the last sample, and reconnects. Browser cells show decoded frames, average decoded FPS, and browser-dropped frames over each retained peer sample span. Boundary samples are the nearest retained Chrome samples. Partial spans and gaps are called out explicitly. The DNS column shows observed publisher DNS errors and browser ICE lookup errors in that order. The browser ICE counts are lower bounds from retained peers.

| Interval ending | Camera RTSP frames / FPS / reconnects | Radar RTSP frames / FPS / reconnects | Camera decoded / FPS / dropped | Radar decoded / FPS / dropped | DNS errors publisher / ICE | WHEP POST 201 / cleanup DELETE 404 |
| --- | --- | --- | --- | --- | --- | --- |
| 03:58:16.404 | 7,190 / 23.94 / 0 | 4,500 / 14.99 / 0 | 5,943 / 19.70 / 916 | 4,464 / 14.79 / 41 | 0 / 0 | 0 / 0 |
| 04:03:16.404 | 7,174 / 23.95 / 0 | 4,316 / 12.53 / 1 | 1,950 / 6.50 / 4,376 | 245 / 14.18 / 0, 17.3 s retained | 0 / 6 | 1 / 1 |
| 04:08:16.404 | 6,819 / 22.22 / 1 | 4,489 / 14.73 / 0 | 206 / 4.18 / 859, 49.3 s retained | 563 / 11.42 / 167, 49.3 s retained | 0 / 0 | 3 / 3 |
| 04:13:16.404 | 7,172 / 23.49 / 0 | 4,398 / 14.82 / 1 | No retained samples | No retained samples | 0 / 0 | 3 / 3 |
| 04:18:16.404 | 7,172 / 23.70 / 0 | 4,485 / 14.96 / 0 | No retained samples | No retained samples | 0 / 0 | 0 / 0 |
| 04:23:16.404 | 7,016 / 23.70 / 1 | 4,389 / 14.97 / 1 | 1,329 / 22.15 / 82, 60.0 s retained | 858 / 14.30 / 0, 60.0 s retained | 0 / 12 | 4 / 4 |

All sampled FFmpeg drop and duplicate counters had zero observed increments. This excludes frames discarded before FFmpeg and frames dropped at the receiver. Frame deltas across encoder replacements sum the observed increments within each encoder lifetime. Eleven camera telemetry reads were unavailable and radar telemetry was present in every sample. In the first five minutes Chrome counted 23 camera freezes totaling 11.838 seconds and 25 radar freezes totaling 10.301 seconds. In minutes 5–10 the original camera peer reported 110.385 seconds of freezes despite steady camera publishing. Chrome receiver sampling sometimes had gaps of approximately 60 seconds.

### Administrator correlation

| Feed | FFmpeg reported broken pipe | First frame after recovery | Subsequent original-path WHEP POST 201 |
| --- | --- | --- | --- |
| Radar | 04:02:34 | 04:02:44 | 04:02:58.754 |
| Camera | 04:06:09 | 04:06:20 | 04:06:31.595 |
| Radar | 04:11:39 | 04:11:43 | 04:11:52.117 |
| Radar | 04:18:23 | 04:18:27 | 04:18:37.579 |
| Camera | 04:20:21 | 04:20:27 | 04:20:31.805 |

The publishers did not fail simultaneously. Additional original-path WHEP sessions opened for **both** feeds near 04:07:44, 04:09:15.889, and 04:21:50.090 UTC without corresponding publisher retries at those times. Chrome confirmed a replacement radar peer connected at 04:03:05.706 and new camera and radar peers connected around 04:21:52. An HTTP 201 establishes WHEP session creation. It does not by itself establish that a peer connected or decoded video.

All 11 failed WHEP requests were session DELETEs with HTTP 404 and the sanitized body `session not found`. Each was followed by a successful session-creation request for that feed. The DELETE responses are cleanup outcomes. The broken pipes, freezes, and new sessions are the interruption evidence. No WHEP POST source timeout, HTTP 400 or 401, or HTTP/2 failure appeared in the captured requests. Publisher logs showed zero DNS lookup failures. Retained Chrome records showed at least 18 ICE lookup errors.

Please correlate the five broken-pipe times with Cloudflare and MediaMTX ingest logs, and the three paired session-recreation times with playback session closure reasons. The evidence establishes both publisher interruptions and session recreation outside those interruptions. It does not establish what closed either connection.

Sanitized evidence lives in `runtime/endurance-publishers.jsonl`, `runtime/endurance-summary.json`, and `runtime/endurance-network-summary.json`. Publisher code, stream paths, credentials, and ESP32 firmware were preserved. The run used the existing live launcher without MQTT, with relay arming disabled.

December 2, 2026. Scope covers the God eye webcam and simulated radar streams. Times are UTC unless marked otherwise. The publisher workstation uses ICT (UTC+7).

## Findings

- **RTSP publishing.** The workstation's two cloudflared clients both logged `lookup iot-rtsp.kh-drdc.com: no such host` at **December 1 16:52:32 UTC (23:52:32 ICT)**. Both FFmpeg instances exited that second. Name resolution was the immediate cause of that failed connection attempt. The logs do not identify why the lookup failed. The same clients also reported TCP resets, EOFs and TCP connect timeouts on other attempts.
- **WebRTC playback.** An earlier 600.641-second publisher test recorded advancing frames on both streams and zero reconnects. Chrome still showed both WebRTC peers being replaced while RTSP remained active. The last replacement pair decoded both feeds for 76.542 seconds of overlap, with five freezes per feed. The Chrome dumps retained replacement peers and did not capture how the original peers ended. Timestamped WHEP request details are unavailable, so the browser errors cannot be matched to individual publisher failures.
- **Attribution.** One simultaneous publishing failure is established on the client DNS path. The underlying resolver failure and the source of the TCP resets remain open. The WebRTC peer replacements during stable RTSP require separate investigation with Factory-AIoT, MediaMTX and Cloudflare logs.

## Windows network measurements

Active interface was Wi-Fi 3 with DHCP. The gateway, DHCP server and configured DNS server were all `192.168.18.1`. The historical TCP reset at 16:25:26 UTC logged a source address on a different private subnet, so the morning measurements represent the current network path.

December 2, 03:07:52–03:08:53 UTC. Concurrent Windows ICMP trains used 61 probes per target.

| Target | Missed replies | RTT min / mean / max |
| --- | ---: | ---: |
| Wi-Fi gateway `192.168.18.1` | 0/61 (0%) | 1 / 2 / 7 ms |
| Cloudflare control `1.1.1.1` | 2/61 (3.3%) | 47 / 52 / 197 ms |
| RTSP Cloudflare Access host `iot-rtsp.kh-drdc.com` | 1/61 (1.6%) | 48 / 50 / 79 ms |
| WebRTC host `iot-webrtc.kh-drdc.com` | 1/61 (1.6%) | 47 / 50 / 79 ms |
| Dashboard `iot.kh-drdc.com` | 1/61 (1.6%) | 47 / 50 / 80 ms |

The three service hostnames missed an ICMP reply at approximately the same point. RTSP and dashboard ping used the same edge address, and WebRTC used the other address. These probes measure ICMP reachability to Cloudflare edges. They did not measure origin connectivity or WebRTC media loss.

Each hostname answered all five Windows A and all five AAAA queries. All three returned `104.21.55.82`, `172.67.145.248`, `2606:4700:3032::ac43:91f8` and `2606:4700:3035::6815:3752`. A follow-up direct query to each of the gateway and `1.1.1.1` resolved all six hostname/type combinations on each resolver. An initial sandboxed attempt timed out and was excluded from the network measurements because restricted network access could affect it.

Each hostname completed five HTTPS root requests. RTSP and dashboard roots returned 200, and the WebRTC root returned 404. Across the 15 requests, curl recorded 6–20 ms for lookup, 56–137 ms from start to TCP connection, 120–223 ms from start to TLS completion, and 240–340 ms total. The probe used HTTP/1.1. The RTSP root probe tested HTTPS reachability to the Access hostname.

## Publisher correlation

On December 1 from 16:17:29 to 17:27:10 UTC, the webcam logged 62 retry events (34 broken pipes, 18 invalid-data exits and 10 frame-progress timeouts), and radar logged 60 (30 broken pipes, 17 invalid-data exits and 13 frame-progress timeouts). This excludes the common final interruption at 17:27:10 UTC, when both logs recorded exit code 3221225786 (Windows control-C status).

For each webcam retry, the nearest radar retry was within 1 second for 11 events, within 5 seconds for 24, and within 30 seconds for 52. A radar event can be the nearest to multiple webcam events. These counts describe timing proximity and do not attribute all retries to a common cause.

| December 1 UTC | Webcam | Radar |
| --- | --- | --- |
| 16:17:29 | FFmpeg broken pipe | FFmpeg broken pipe |
| 16:21:51 | FFmpeg broken pipe | FFmpeg broken pipe |
| 16:25:22–16:25:26 | cloudflared TCP reset and FFmpeg exit at 16:25:26 | cloudflared TCP reset at 16:25:22 |
| 16:52:32 | cloudflared DNS failure and FFmpeg exit | cloudflared DNS failure and FFmpeg exit |
| 17:22:18–17:22:19 | Frame-progress timeout at 17:22:19 | Frame-progress timeout at 17:22:18 |

The inherited cloudflared output in the two publisher logs contains 50 error lines. Webcam recorded 13 DNS lookup failures, 9 TCP resets and 5 EOF/connect errors. Radar recorded 11 DNS lookup failures, 10 TCP resets and 2 EOF/connect errors. These are log-line counts and can include repeated attempts.

## WHEP and HTTP investigation

| Browser symptom | Evidence and server-side check |
| --- | --- |
| WHEP POST 400 | Chrome saw a rejected signaling request. Check the response body and MediaMTX offer parsing, path, and publisher availability at that timestamp. |
| WHEP POST and OPTIONS 401 | Unauthenticated direct player GETs and WHEP OPTIONS returned 401 with a MediaMTX Basic challenge through Cloudflare. Compare the browser's authentication and preflight behavior with the origin's decision for the signed-in failures. |
| WHEP session DELETE 404 | Compare the session's creation, closure and cleanup timestamps. A DELETE after expiry is possible. The separate root 404 establishes WebRTC-host reachability only. |
| HTTP/2 protocol errors and timeouts | Chrome reported WHEP protocol errors and timeouts, plus a dashboard `/version.json` timeout. Match edge and origin request logs for stream resets, connection closure, upstream latency or timeouts. The curl probes used HTTP/1.1 and did not reproduce authenticated HTTP/2 signaling. |

Please correlate Cloudflare Access, edge, tunnel and MediaMTX publisher logs around **16:17:29, 16:21:51, 16:25:22–26 and 16:52:32 UTC on December 1**. For the playback investigation, start with **15:59–16:16 UTC on December 1**, which covers the saved Chrome peer captures. Provide UTC timestamps, CF-Ray or request IDs, request method and route, edge and origin status, auth decision, publisher or WHEP session lifecycle, and any reset or timeout reason. Omit credential headers, session tokens and ICE credentials. If the DNS event recurs, correlate the workstation resolver result with its gateway's DNS forwarding logs and an independent resolver query taken at the same instant.

## Verification status

No fix was confirmed or applied. No FFmpeg or cloudflared publisher process was visible during the morning checks, and the status snapshots were stale. The most recent playback evidence is historical. After a confirmed fix, rerun the existing authenticated launcher and observe both signed-in widgets for at least ten minutes while recording publisher counters, browser decode and peer continuity, and timestamped DNS, latency and WHEP results.

## Signed-in platform inspection

The sidebar shows **Control Panel**, **Dashboards**, and **Widgets** under Devices, plus **Getting Started**, **Widget guide**, and **News** under Resources. The inspection used the existing Chrome session for dashboard 13, God eye.

| Factory-AIoT assistant instruction | Result for this account |
| --- | --- |
| Widgets → Broadcast → Streaming logs | **Incorrect.** Widgets → View opens Overview, Connect, and Guide. Broadcast is a dashboard tab at Dashboards → God eye → Broadcast. It showed “No broadcast data” and explained that published device messages appear there. No streaming log controls were visible. |
| MQTT Clients → Devices → MediaMTX diagnostics | **Incorrect.** The sidebar has no MQTT Clients entry. Dashboards → God eye → Devices showed “0 online” and “No devices found,” with an explanation that devices appear when connected using the dashboard username. No MediaMTX or session diagnostics were visible. |
| Widgets → Widget Configuration → `config_json` | **Partly accurate.** Widgets → View → Overview shows configuration as labeled fields. There was no Widget Configuration tab or raw `config_json` field for these widgets. The Widget guide lists Video URL and Live Camera separately. Both target widgets display Live Camera as their type. |
| MQTT Clients → Broadcast → Network diagnostic tools | **Incorrect.** The actual Broadcast panel is the dashboard's device-message view. No network diagnostic controls were visible. |
| Help → Contact Support | **Unverified.** The sidebar's `/help` link is labeled Widget guide. The guide index, Live Camera guide, and Getting Started showed no Contact Support route. DRDC publishes a technical contact for general integration and platform questions via Telegram `@drdc_cambodia` or WhatsApp `+855 12 341 002`. A dedicated Factory-AIoT support channel could not be confirmed. [DRDC technical contact](https://drdc-web.drsys.asia/technology/contact) |

### Widget configuration

Open **Widgets → View → Overview** for each row assigned to **God eye**. The two video widgets were Active, with I/O Type Output. The control panel showed the full paths below. Both Overview pages displayed rotation 0, flip none, fit contain, autoplay enabled, and snapshot and timestamp-overlay settings disabled.

| Widget | Type | Full path |
| --- | --- | --- |
| [Detechtion, ID 82](https://iot.kh-drdc.com/widgets/82) | Live Camera | `factory.io/Kaine/esp32_object_detechtion` |
| [SIMULATED RADAR, ID 109](https://iot.kh-drdc.com/widgets/109) | Live Camera | `factory.io/Kaine/skywatch_simulated_radar` |

The dashboard also has a separate SIMULATED RADAR Textbox, ID 83, on `factory.io/Kaine/esp32_ultrasonic`.

### Browser network evidence

Chrome DevTools → Network captured requests generated by normal dashboard opening and player retries. Both players contacted `iot-webrtc.kh-drdc.com` on their configured stream paths with `/low/whep` appended. Both showed successful 204 preflights and repeated 400 responses. The first visible 400 responses took 2.24 seconds for camera and 2.32 seconds for radar. A later pair took 10.13 seconds each.

The inspected camera request was a POST. Its HTTP 400 JSON response reported that the source of `factory.io/Kaine/esp32_object_detechtion/low` had timed out. The radar returned HTTP 400 too, but its response body could not be verified. The camera response establishes a source timeout for that request. It does not establish the cause of the timeout or explain the historical 401, DELETE 404, or HTTP/2 errors.

The signed-in interface exposed playback state and quality controls. The inspected panels exposed no server streaming logs, WHEP authentication or session records, or MediaMTX session history. Chrome's request observations provide client-side evidence for the administrator. No dashboard changes were made during this inspection.

## Live comparison of Low and original quality

### Verified findings

On December 2, both existing publishers were started through the normal live launcher on their original paths. From 03:33:54.493 UTC through the recorded browser requests, 209 roughly one-second samples showed fresh publishing status, advancing frames, unchanged encoder and tunnel PIDs, and zero reconnects on both feeds. Camera advanced from 1,827 to 6,887 frames and radar from 1,152 to 4,313. After this comparison window, the camera accumulated one reconnect and resumed publishing. Radar remained at zero reconnects through the last sample at 03:42:58.682 UTC.

The player’s **Quality** menu offers **High**, **Medium**, and **Low**. On this signed-in dashboard load, the current selection was Low and both players requested `/low/whep`. Selecting High on radar switched it to the original path with `/whep` appended. This verifies that the selected quality can determine the path. The inspection did not establish how the initial selection was chosen or whether there is an automatic fallback. Medium was not tested.

| Chrome request start (December 2 UTC) | Widget and route | Status | Sanitized response and duration |
| --- | --- | --- | --- |
| 03:34:20.243 and 03:34:20.245 | Radar Low OPTIONS | 204 on both | Empty |
| 03:34:20.245 (two requests) | Camera Low OPTIONS | 204 on both | Empty |
| 03:34:20.766 | Radar Low POST | 201 | SDP withheld. 5,198 ms. |
| 03:34:20.767 | Camera Low POST | 201 | SDP withheld. 682 ms. |
| 03:37:05.425 | Radar Low session DELETE after quality switch | 404 | `session not found`. 471 ms. |
| 03:37:05.428 and 03:37:05.432 | Radar original OPTIONS | 204 on both | Empty |
| 03:37:06.742 | Radar original POST | 201 | SDP withheld. 1,268 ms. |
| 03:37:22.686 | Radar original session DELETE during dashboard departure | 404 | `session not found`. 308 ms. |
| 03:37:22.689 | Camera Low session DELETE during dashboard departure | 404 | `session not found`. 346 ms. |
| 03:46:12.198 | Camera original POST | 201 | SDP withheld. 2,816 ms. |
| 03:48:52.109 | Camera original session DELETE | 404 | `session not found`. 714 ms. |
| 03:48:53.253 | Camera original POST | 201 | SDP withheld. 1,739 ms. |

Both Low players showed Live. Both widgets also showed Live at High, using the original routes. The first radar POST took 5,198 ms at Low and 1,268 ms at High. The first camera POST took 682 ms at Low and 2,816 ms at High. These are individual setup requests from different times. Both original publishers remained healthy through 03:37:24 UTC. The later camera High requests fell outside the synchronized sampling window, though fresh publisher status files were present after the test. No WHEP POST source timeout appeared in either capture. The historical camera 400 remains a separate observation without contemporaneous healthy publisher telemetry.

Request starts and redacted outcomes are in `runtime/whep-quality-requests.json`. Publisher samples are in `runtime/whep-quality-publishers.jsonl`. The shareable request extract excludes headers, queries, session identifiers and SDP.

### Hypotheses still open

The historical 400 may reflect a slow or unavailable source behind the derived Low path. Confirming whether it can occur while the original feed is healthy requires a matching live capture or server-side logs correlating the original publisher, derived source lifecycle, and WHEP timeout. The DELETE 404s during a quality switch and dashboard departure establish that the requested sessions were missing at cleanup time. The capture does not establish when or why the sessions closed.
