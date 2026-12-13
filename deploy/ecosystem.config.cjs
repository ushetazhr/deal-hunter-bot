// PM2 process file for deal-hunter-bot (Linux/macOS/Windows VPS).
// Usage (from the bot checkout on the VPS):
//   pm2 start deploy/ecosystem.config.cjs
//   pm2 save            # persist process list for reboot
//   pm2 startup         # print the boot command for your user (run it once)
// Then: pm2 start deploy/ecosystem.config.cjs --only deal-hunter
// The bot itself loads .env (main.py) - no env vars needed here.
'use strict';

const path = require('path');

const here = __dirname; // deploy/
const botDir = path.resolve(here, '..');
const isWindows = process.platform === 'win32';
const python = isWindows
  ? path.join(botDir, '.venv', 'Scripts', 'python.exe')
  : path.join(botDir, '.venv', 'bin', 'python');

module.exports = {
  apps: [
    {
      name: 'deal-hunter',
      script: path.join(botDir, 'main.py'),
      interpreter: python,
      args: '',
      cwd: botDir,
      autorestart: true,
      watch: false,
      // Backoff on crash so a broken config does not hammer Telegram.
      exp_backoff_restart_delay: 5000,
      max_restarts: 50,
      min_uptime: '30s',
      kill_timeout: 20000,
      instances: 1,
      exec_mode: 'fork',
      // App logs daily under logs/ too; keep PM2 copies bounded.
      out_file: path.join(botDir, 'logs', 'pm2-out.log'),
      error_file: path.join(botDir, 'logs', 'pm2-err.log'),
      merge_logs: true,
      max_memory_restart: '1G',
    },
  ],
};
