# Systemd Deployment

## Install
```bash
sudo cp /opt/dut-pulse/deploy/dut-pulse.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dut-pulse
```

## Status & logs
```bash
systemctl status dut-pulse
journalctl -u dut-pulse -f
journalctl -u dut-pulse --since '10 min ago'
```

## Config knobs (edit unit + reload)
- 端口:改 `ExecStart` 的 `--port`
- 数据库:改 `Environment=DUT_PULSE_DSN=postgres://...`(由 `scripts/install.sh` 渲染 `__DUT_PULSE_DSN__` 占位写入)
- 用户:改 `User=` 和 `Group=`,确保该用户在每台目标主机都有 `~/.ssh/authorized_keys` 免密

改完:
```bash
sudo systemctl daemon-reload && sudo systemctl restart dut-pulse
```

## 关键安全决定
- `ProtectSystem=strict` + `ReadWritePaths=/var/lib/dut-pulse` —— 进程只能写 DB 目录,代码与系统目录全部只读。
- `User=<DUT_USER>`(由 `scripts/install.sh` 在部署时根据 `$DUT_USER` 环境变量替换 `__DUT_USER__` 占位)—— 非 root,SSH 出站走该用户的 `~/.ssh/`(已配目标主机免密)。
- `NoNewPrivileges=true` —— 即使代码被注入,也不能 `sudo` 升级。

## 不启用的项
- `DynamicUser=true` —— 需要 stable user 用既有 SSH key,不能 dynamic。
- `ProtectHome=true`(完全锁住)—— SSH 需要读 `~/.ssh/`,所以用 `read-only` 折中。
