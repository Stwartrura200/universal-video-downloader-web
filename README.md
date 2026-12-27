# 万能视频下载器 Web版（免费云部署）

中文：万能视频下载器：1000+网站、无水印、清晰度多档、自定义时段，双击启动，下载即播。
English: Universal downloader: 1000+ sites, no watermark, multi-quality, custom clips, double-click run, plays instantly.

贴链接解析，清晰度多档可选（默认最高清），无水印原始流，可自定义下载时段，也可只提取 MP3/M4A。下载自动转通用 MP4（H.264），手机电脑直接播放。右上角中英文切换。苹果安卓手机浏览器打开就能用，下载存到「文件」App，可再存相册。

## 部署到 Render 免费版（不用掏钱，完整步骤）

1. 把本文件夹所有文件上传到 GitHub 仓库（文件放仓库根目录，不要套文件夹；每个文件都远小于 25MB）。
2. 打开 render.com，点 Get Started，用 GitHub 账号登录（Sign in with GitHub），授权。
3. 进 Dashboard 后点右上角 New + → Blueprint。
4. 选择刚上传的仓库，Render 会自动读 render.yaml，点 Apply / Deploy。
5. 等几分钟构建完成，页面上方会出现网址，形如 https://universal-video-downloader.onrender.com ，打开就能用，把网址发给别人即可。

如果不用 Blueprint：New + → Web Service → 选仓库 → Runtime 选 Docker → Plan 选 Free → Create Web Service。

## 免费版说明（如实）

- 免费版闲置约 15 分钟会休眠，首次打开要等约 1 分钟唤醒，属正常。
- 单文件上限 400MB（可用环境变量 MAX_MB 改），大文件请用桌面版。
- 服务器在国外，国内打开可能慢；YouTube 等个别站可能对云服务器 IP 限流或要求登录，解析失败时换 B站等站或用桌面版。
- 仅供个人学习使用，请只下载自己有权保存的内容，遵守当地法律法规与平台条款。基于开源项目 yt-dlp。

## 本地运行

pip install -r requirements.txt 后 python app.py，打开 http://127.0.0.1:5000 （需本机有 ffmpeg）。
