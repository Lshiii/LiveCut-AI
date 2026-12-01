# LiveCut AI Docker 演示

[English instructions](#english)

这个下载包面向 x64 电脑，需要支持 Compose 的 Linux/amd64 Docker 引擎。Windows 请在 Docker Desktop 中使用 Linux 容器模式。工作台镜像随包提供。如果本机缺少指定版本的 MySQL 镜像，Docker 会在首次启动时联网拉取。

解压后，在包含 `compose.json` 的目录中执行。

```sh
docker image load -i livecut-demo-image.tar.gz
docker compose -f compose.json up --no-build
```

等终端打印 **Open the demo**，打开后面的完整链接进入准备好的试剪任务。工作台的默认地址是 [127.0.0.1:18180](http://127.0.0.1:18180/)。如果端口被占用，启动前设置环境变量 `LIVECUT_DEMO_HOST_PORT`。

演示素材、任务和成片使用容器的临时存储。先下载需要保留的 MP4，再按 Ctrl+C 停止，并在同一目录运行。

```sh
docker compose -f compose.json down
```

在 Linux 运行 `sha256sum -c SHA256SUMS` 可核对下载文件。Windows PowerShell 可用 `Get-FileHash -Algorithm SHA256 livecut-demo-image.tar.gz`，将结果与 `SHA256SUMS` 对照。镜像构建信息见 `build.json`。

## English

This bundle requires an x64 computer with a Linux/amd64 Docker engine and Docker Compose. On Windows, use Docker Desktop in Linux container mode. The workbench image is included. If the pinned public MySQL image is missing locally, Docker downloads it on first start.

Extract the bundle, then run these commands from the directory containing `compose.json`.

```sh
docker image load -i livecut-demo-image.tar.gz
docker compose -f compose.json up --no-build
```

Wait for **Open the demo** and open the full URL shown to go straight to the prepared editing job. The workbench defaults to [127.0.0.1:18180](http://127.0.0.1:18180/). If that port is in use, set `LIVECUT_DEMO_HOST_PORT` before starting.

The demo stores its media, jobs, and exports in temporary container storage. Download any MP4 you want to keep, press Ctrl+C, and run this command from the same directory.

```sh
docker compose -f compose.json down
```

On Linux, run `sha256sum -c SHA256SUMS` to verify the files. On Windows PowerShell, run `Get-FileHash -Algorithm SHA256 livecut-demo-image.tar.gz` and compare the result with `SHA256SUMS`. See `build.json` for image build details.
