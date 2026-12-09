# 部署到服务器 / 挂进门户

这个目录是给“把 s2v 放到服务器上，再挂进网站工具 app”用的。当前工具已经具备：

- 单密码登录（`S2V_PASSWORD`），不建账号、不保存任何用户进度；
- 上传、Key、日志、成片只存在临时目录，页面刷新/关闭即清理；
- 可选 `S2V_TRUSTED_HEADER`，让门户反代直接注入登录用户，免二次登录。

## 方式 A：Docker（推荐）

```bash
cd deploy
cp .env.example .env
# 编辑 .env，至少把 S2V_PASSWORD 改成强密码
docker compose up -d --build
curl -I http://127.0.0.1:8765/login   # 应返回 200
```

容器里 `/tmp` 是 tmpfs，`runs/`、模型缓存、上传和成片都不会写宿主机磁盘；容器重启即全部消失。对外只暴露 `127.0.0.1:8765`，再由 Nginx 套 TLS：

```bash
sudo cp nginx-s2v.conf /etc/nginx/sites-available/s2v
sudo ln -s /etc/nginx/sites-available/s2v /etc/nginx/sites-enabled/s2v
sudo nginx -t && sudo systemctl reload nginx
```

## 方式 B：systemd（不用 Docker）

```bash
sudo useradd -r -s /usr/sbin/nologin s2v
sudo mkdir -p /opt/s2v /var/lib/s2v-runs
sudo chown -R s2v:s2v /opt/s2v /var/lib/s2v-runs
# 把项目复制到 /opt/s2v，建 .venv 并 pip install -r requirements.txt
sudo cp deploy/s2v.service /etc/systemd/system/s2v.service
sudo cp deploy/.env.example /etc/s2v.env && sudo chmod 600 /etc/s2v.env
sudo systemctl daemon-reload && sudo systemctl enable --now s2v
```

## 挂进“网站工具 app”

两种做法，按门户的能力选：

1. **子域名 + 链接/iframe（最省事）**
   门户里加一个卡片，链接到 `https://s2v.example.com/`。工具自己有登录页；iframe 需要门户和工具都允许被嵌入，且第三方 Cookie 策略可能影响登录，优先用新标签页打开。

2. **门户已有统一登录，做免二次登录**
   让门户反代在转发时注入 `X-Portal-User`，并设置：
   ```bash
   S2V_TRUSTED_HEADER=X-Portal-User
   ```
   同时保证 8765 只监听 `127.0.0.1`，外部无法直接访问，否则可以伪造该头。这样打开工具不再显示登录页。

## 刷新即清理的边界

- 页面 `pagehide`/刷新/关闭标签时，前端用 `sendBeacon('/api/cleanup')` 删除当前任务目录；服务端另有 `S2V_JOB_TTL`（默认 30 分钟）和 `S2V_MAX_JOB_TTL`（默认 4 小时）兜底。
- 登录 Cookie 只保存会话，不保存任何任务、文件、Key。
- 浏览器可能自动填充表单，页面加载时会显式清空 Key 输入框；服务端从不在响应/日志里回显 Key。
- 下载要在刷新前完成；刷新后成片会被删掉，这是按你的要求故意做的。

## 还差什么

“大版服务器的网站工具 app”的源码/SSH 入口不在当前机器上，所以这里给的是可部署的独立服务 + 门户挂载方式；如果要直接改门户代码、把入口做进它自己的导航/权限体系，需要把门户仓库或服务器入口给我。
