# Home Assistant add-ons

A small personal repository of Home Assistant add-ons.

## Installation

1. In Home Assistant open *Settings → Add-ons → Add-on Store*.
2. Open the menu (three dots) → *Repositories* and add `https://github.com/GregKolod/add-ons`.
3. Refresh the page – the add-ons below will appear in the store.

## Add-ons

| Add-on | Description |
|---|---|
| [Radio Stream RDS](radio_stream_rds) | Identifies the song currently playing on an internet radio stream, even when the station publishes no track titles. Web panel, schedule slots, MQTT entities. |
| [RTL2HASSIO](rtl2hassio) | Receives 433 MHz sensor data with an RTL-SDR dongle (rtl_433) and publishes it to Home Assistant over MQTT discovery. |

## Radio Stream RDS

Many talk and news stations do not send ICY/RDS track metadata. This add-on captures a short audio sample from the stream at a fixed interval, fingerprints it with Shazam (`shazamio`) and publishes the result to Home Assistant.

### Features

- Ingress web panel in the HA sidebar: station list, polling interval (1–240 min), sample length (5–40 s).
- Up to 5 daily time slots (local time, overnight ranges supported). With no slot enabled it runs 24/7.
- Works with any stream `ffmpeg` can read (MP3, AAC, HLS).
- Last recognized track with cover art, recognition date and time, and a history of the last 10 tracks.
- Settings, history and last result persist across restarts.
- "Check now" button works at any time, also outside the schedule.

### Home Assistant entities (MQTT discovery)

| Entity | Purpose |
|---|---|
| `sensor.radio_stream_now` | Current result ("Artist - Title" or "Brak utworu"); attributes include `artist`, `track`, `cover`, `url`, `last_found`, `history`, `station`. |
| `sensor.radio_stream_status` | idle / downloading / recognized / no match / outside schedule / error. |
| `sensor.radio_stream_last_check_time` | Exact local time of the last check (text). |
| `sensor.radio_stream_last_check` | Last check as a timestamp sensor. |
| `switch.radio_stream_monitoring` | Turns the periodic polling on or off. |
| `button.radio_stream_check_now` | Runs one recognition immediately. |

### Requirements

- An MQTT broker (for example the Mosquitto add-on) with the MQTT integration enabled.
- `aarch64` or `amd64` host.

### Notes

- Shazam is an unofficial API and may rate-limit or change without notice.
- Speech usually returns no match, but background noise can occasionally be matched to unrelated tracks. A longer sample and schedule slots limited to music blocks reduce this.
- The web panel is in Polish.
- Previously published as `radiownet_now`; entity IDs changed from `radio_wnet_*` to `radio_stream_*`.

Maintainer: GK
