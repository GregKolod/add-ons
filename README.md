# Home Assistant add-ons

Prywatne repozytorium dodatków (add-ons) do Home Assistanta.

## Instalacja

1. W Home Assistant otwórz *Ustawienia → Dodatki → Sklep z dodatkami*.
2. Z menu (trzy kropki) wybierz *Repozytoria* i dodaj adres: `https://github.com/GregKolod/add-ons`.
3. Odśwież stronę – dodatki pojawią się w sklepie.

## Dodatki

| Dodatek | Opis |
|---|---|
| [`radiownet_now`](radiownet_now) | Rozpoznaje utwory ze streamu radiowego (Shazam). Panel WWW w HA (ingress): wybór stacji, interwał, długość próbki, do 5 slotów godzinowych, historia z okładkami. Wyniki trafiają do HA przez MQTT discovery (sensory, przełącznik, przycisk). Wymaga brokera MQTT. |
| `bt-mqtt-gateway` | Bramka Bluetooth → MQTT. |
| `rtl2hassio`, `rtl2hassiodev` | Dodatki RTL-SDR dla Home Assistanta (wersja stabilna i deweloperska). |

## Radio Wnet Now – w skrócie

- stream pobierany przez `ffmpeg`, rozpoznawanie przez `shazamio`,
- encje: `sensor.radio_wnet_now`, `sensor.radio_wnet_status`, `sensor.radio_wnet_last_check_time`, `sensor.radio_wnet_last_check`, `switch.radio_wnet_monitoring`, `button.radio_wnet_check_now`,
- architektury: `aarch64`, `amd64`.

Maintainer: GK
