# unifi-gateway-ntopng

[English documentation](README.md)

Emulátor brány UniFi pro linuxové routery s integrací ntopng pro zobrazení provozu podle aplikací v UniFi Network.

Tato verze přidává do [amd989/unifi-gateway v0.3.0](https://github.com/amd989/unifi-gateway/releases/tag/v0.3.0) volitelný sběrač dat z ntopng. Nástroj ntopng sleduje provoz a pomocí nDPI rozpoznává aplikace. Sběrač čte přes HTTPS čítače jednotlivých zařízení, přiřazuje podporovaným aplikacím identifikátory UniFi a ukládá přehled na routeru. Emulátor jej přidává do pravidelných zpráv `inform` pro UniFi Network.

Integrace vznikla na linuxovém routeru s vlastním UniFi OS Serverem a emulovanou bránou Gateway Lite (`UXG`). Jednotlivé verze UniFi Network mohou statistiky zobrazovat různě. Základní konfiguraci brány a řešení potíží popisuje [dokumentace původního projektu](UPSTREAM.md).

## Požadavky

- Debian nebo Ubuntu s Pythonem 3 a systemd. V příkladu běží emulátor ve virtuálním prostředí Pythonu.
- Běžící UniFi Network, který je pro emulátor dostupný na komunikačním portu `inform`, obvykle TCP `8080`.
- Běžící ntopng, který sleduje rozhraní LAN nebo zrcadlenou kopii jeho provozu. [REST API v2](https://www.ntop.org/guides/ntopng/api/rest/api_v2.html) musí pro sledovaná zařízení poskytovat pole `ip`, `mac`, `ndpi`, `seen.first` a `seen.last`.
- Účet ntopng s přístupem ke sledovanému rozhraní a důvěryhodný certifikát HTTPS pro název hostitele ntopng. Sběrač zpracovává jednu síť IPv4.

## Instalace emulátoru brány

Na linuxovém routeru stáhni zdrojový kód a nainstaluj závislosti. Příklad používá cestu `/opt/unifi-gateway-ntopng`.

```sh
sudo apt update
sudo apt install git python3 python3-venv iproute2 iputils-ping
sudo git clone --branch ntopng-v0.3.0.1 https://github.com/spacekkt/unifi-gateway-ntopng.git /opt/unifi-gateway-ntopng
cd /opt/unifi-gateway-ntopng
sudo python3 -m venv .venv
sudo .venv/bin/python -m pip install -r requirements.txt
```

Při nové instalaci vytvoř účet služby, zkopíruj vzorovou konfiguraci původního projektu a uprav ji.

```sh
id unifi-gateway >/dev/null 2>&1 || sudo useradd --system --user-group \
  --home-dir /var/lib/unifi-gateway --no-create-home --shell /usr/sbin/nologin unifi-gateway
sudo install -d -o unifi-gateway -g unifi-gateway -m 0750 /etc/unifi-gateway
sudo test -e /etc/unifi-gateway/unifi-gateway.conf || sudo install \
  -o unifi-gateway -g unifi-gateway -m 0640 \
  conf/unifi-gateway.sample.conf /etc/unifi-gateway/unifi-gateway.conf
sudoedit /etc/unifi-gateway/unifi-gateway.conf
```

Pro Gateway Lite nastav `device = UXG`, `device_display = Gateway Lite` a verzi firmwaru, kterou očekává tvůj kontroler. Vyplň `lan_ip`, `lan_mac` a skutečné názvy síťových rozhraní routeru v položce `ports`. Emulovaný port `eth0` odpovídá síti LAN a `eth1` síti WAN. V nasazení, kde integrace vznikla, je LAN připojená přes linuxový bridge a WAN přes PPP. Použij názvy rozhraní svého routeru. Podrobnosti najdeš v [konfiguraci Gateway Lite](UPSTREAM.md#emulating-a-gateway-lite-uxg-instead-of-a-usg).

Na novém stroji nainstaluj a spusť službu emulátoru.

```sh
sudo install -m 0644 deployment/unifi-gateway-source.service /etc/systemd/system/unifi-gateway.service
sudo systemctl daemon-reload
sudo systemctl enable --now unifi-gateway.service
```

Při přechodu ze stávající instalace ponech aktuální službu, její účet a konfiguraci brány. Zkontroluj výstup `systemctl cat unifi-gateway.service` a zálohuj konfiguraci. Příkazem `sudo systemctl edit unifi-gateway.service` nastav spuštění emulátoru ze zdrojového kódu a čtení místního přehledu DPI. Sběrač v tomto návodu běží pod účtem `unifi-gateway`. Pokud tvoje služba používá jiný účet, nastav stejný účet i sběrači.

```ini
[Service]
ExecStart=
ExecStart=/opt/unifi-gateway-ntopng/.venv/bin/python /opt/unifi-gateway-ntopng/unifi_gateway.py run
Environment=UNIFI_GW_DPI_STATE=/var/lib/unifi-gateway-ntopng/state.json
```

Po úpravě stávající služby spusť `sudo systemctl restart unifi-gateway.service`. Pokud zachováš konfiguraci už adoptované brány, může dál používat stejnou identitu a nastavení kontroleru. Při nové adopci postupuj podle [návodu původního projektu](UPSTREAM.md#3-adopt-to-controller). U nové služby a kontroleru v místní síti můžeš použít tento příkaz.

```sh
sudo -u unifi-gateway env UNIFI_GW_CONFIG=/etc/unifi-gateway/unifi-gateway.conf \
  /opt/unifi-gateway-ntopng/.venv/bin/python \
  /opt/unifi-gateway-ntopng/unifi_gateway.py set-adopt -s http://controller.example.net:8080/inform
```

V adrese použij skutečný název nebo IP adresu kontroleru. Adopci dokonči v UniFi Network. Pokud kontroler během adopce vyžádá další zprávu `inform`, příkaz spusť znovu.

## Zapnutí sběrače ntopng

V ntopng vytvoř vyhrazený účet s přístupem ke sledovanému rozhraní. V konfiguračním souboru nastav název hostitele pro HTTPS, port, účet, ID sledovaného rozhraní a síť IPv4. Pokud ntopng používá vlastní certifikační autoritu, nainstaluj její certifikát a v `UNIFI_NTOPNG_CA` uveď cestu k němu. Název hostitele musí odpovídat certifikátu HTTPS.

```sh
cd /opt/unifi-gateway-ntopng
sudo test -e /etc/unifi-gateway/ntopng.env || sudo install -m 0644 \
  deployment/ntopng.env.example /etc/unifi-gateway/ntopng.env
sudoedit /etc/unifi-gateway/ntopng.env
sudo test -e /etc/unifi-gateway/ntopng.password || sudo install -m 0600 \
  /dev/null /etc/unifi-gateway/ntopng.password
sudoedit /etc/unifi-gateway/ntopng.password
```

Do souboru `ntopng.password` vlož pouze heslo účtu ntopng. Systemd ho předá sběrači přes `LoadCredential`. Pokud `UNIFI_NTOPNG_CA` není nastavená, použije sběrač systémové úložiště důvěryhodných certifikátů. Do volitelné proměnné `UNIFI_NTOPNG_EXCLUDE` můžeš zadat adresy IPv4 oddělené čárkami, například adresu routeru. Pokud je hostitel ntopng zadaný jako IPv4 adresa, sběrač ji vynechá automaticky.

```sh
sudo install -m 0644 deployment/unifi-gateway-ntopng.service deployment/unifi-gateway-ntopng.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start unifi-gateway-ntopng.service
sudo systemctl enable --now unifi-gateway-ntopng.timer
sudo journalctl -u unifi-gateway-ntopng.service -n 20 --no-pager
```

V logu hledej řádky `DPI_POLL`. První úspěšný odečet uloží výchozí hodnoty čítačů. Vytvoř běžný provoz z klienta ve sledované síti, počkej na další odečet a ověř, že `new_bytes` má nenulovou hodnotu. Potom zkontroluj přehled provozu podle aplikací v UniFi Network. Pokud `clients` zůstává na nule, zkontroluj vybrané rozhraní, podsíť a MAC adresy klientů. Ověř také v ntopng, že vidí jejich provoz.

## Jak se počítá provoz

- Čítače sledují přírůstky od prvního úspěšného odečtu. Když se změní čas prvního zaznamenání zařízení nebo se čítač vynuluje, sběrač uloží novou výchozí hodnotu.
- Podporovaným názvům aplikací nDPI sběrač přiřazuje identifikátory z katalogu UniFi. Ostatní provoz vykazuje v obecné kategorii.
- Emulátor používá přehledy staré nejvýše 120 sekund. Při chybějícím, chybném nebo zastaralém přehledu dál odesílá běžné údaje o bráně.
- Místní přehled obsahuje adresy klientů a čítače provozu podle aplikací. Uchovávej ho na routeru s běžnými oprávněními služby.

## Vývoj a testy

```sh
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

Licence MIT. Viz [LICENSE](LICENSE) a [poděkování původním autorům](UPSTREAM.md#acknowledgments).
