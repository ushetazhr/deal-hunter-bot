# Deploy VPS — deal-hunter-bot

Bot ini memantau marketplace dan mengontrol dirinya lewat Telegram. Di VPS
dia harus **jalan terus**: auto-start saat boot, auto-restart saat crash.
Ada tiga cara, pilih **satu** (jangan dua-duanya aktif barengan):

| Cara | Cocok untuk | File |
|---|---|---|
| **systemd (rekomendasi)** | VPS Linux (Ubuntu/Debian) | `deploy/systemd/deal-hunter.service` + `deploy/install-systemd.sh` |
| **PM2** | VPS Linux/macOS/Windows, multi-proses | `deploy/ecosystem.config.cjs` |
| **cron watchdog** | fallback sederhana, tanpa supervisor | `deploy/watchdog.sh` + `deploy/install-cron.sh` |

Scan loop-nya sudah bawaan di `main.py` (`SCAN_INTERVAL_SECONDS = 90`),
jadi **tidak perlu cron untuk scanning** — cron di sini hanya watchdog
penjaga proses. Jangan buat cron yang menjalankan `main.py` langsung
per-menit; itu akan bikin instance ganda.

## Persiapan di VPS (sekali)

```bash
sudo apt update && sudo apt install -y python3 python3-venv git
git clone <repo-kamu> /opt/deal-hunter-bot   # atau copy manual
cd /opt/deal-hunter-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install --with-deps chromium
# .env (jangan dicommit): TELEGRAM_BOT_TOKEN=..., TELEGRAM_CHAT_ID=...
# Login browser sekali (headed): butuh layar/Xvfb di VPS, atau login di
# mesin lokal lalu copy folder browser_profiles/meta_session ke VPS.
.venv/bin/python login_setup.py
```

> Catatan: profil browser (`browser_profiles/meta_session`) berisi cookie
> sesi Facebook/Threads/Shopee. Pindahkan dengan aman (scp/rsync), jangan
> commit ke git.

## Cara 1 — systemd (Linux, rekomendasi)

```bash
cd /opt/deal-hunter-bot
sudo bash deploy/install-systemd.sh
# -> enabled (jalan saat boot), BELUM distart sekarang.
sudo systemctl start deal-hunter
sudo systemctl status deal-hunter
journalctl -u deal-hunter -f
```

Restart manual: `sudo systemctl restart deal-hunter`
Stop/start: `sudo systemctl stop/start deal-hunter`
Matikan auto-start: `sudo systemctl disable deal-hunter`

## Cara 2 — PM2 (Linux/macOS/Windows)

```bash
npm i -g pm2
cd /opt/deal-hunter-bot
pm2 start deploy/ecosystem.config.cjs
pm2 save
pm2 startup        # jalankan perintah yang dicetak (sekali, untuk boot)
pm2 logs deal-hunter
pm2 restart deal-hunter
```

## Cara 3 — cron watchdog (fallback)

```bash
cd /opt/deal-hunter-bot
bash deploy/install-cron.sh
crontab -l
tail -f logs/watchdog.log
```

`watchdog.sh` hanya men-start bot bila tidak ada proses `main.py` yang
jalan; aman dipasang bersama systemd/PM2 sebagai jaring pengaman terakhir.

## Windows (lokal / VPS Windows)

Task Scheduler sudah tersedia di `setup_autostart.ps1` (trigger
**AtStartup + AtLogOn**, auto-restart 999x). Di mesin ini task-nya
**sengaja belum di-register** — register hanya di VPS:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_autostart.ps1 -Action Install
powershell -ExecutionPolicy Bypass -File .\setup_autostart.ps1 -Action Status
```

Watchdog 5-menit versi Windows: `scripts/install-cron.ps1` (opsional,
Task Scheduler "every 5 minutes" menyalakan `scripts/watchdog.ps1`).

## Log & rotasi

- App menulis `logs/app_YYYY-MM-DD.log` harian + `logs/all_discoveries.csv`.
- systemd: `journalctl -u deal-hunter`.
- Rotasi log Linux: `deploy/logrotate/deal-hunter` (14 hari, harian) —
  terpasang otomatis oleh `install-cron.sh` bila bisa menulis
  `/etc/logrotate.d/`.

## Keamanan

- `.env` hanya di VPS, mode `600`, tidak pernah dicommit.
- Jalankan bot sebagai user non-root (`dealhunter` pada template systemd;
  `install-systemd.sh` menyesuaikan dengan user pemilik checkout).
- Update: `git pull` lalu restart service pilihanmu.
