# LiveCut AI Docker 演示

[English instructions](#english)

这个下载包面向 x64 电脑，需要支持 Compose 的 Linux/amd64 Docker 引擎。Windows 请在 Docker Desktop 中使用 Linux 容器模式。工作台镜像随包提供。如果本机缺少指定版本的 MySQL 镜像，Docker 会在首次启动时联网拉取。

在 Windows 上解压后，用 PowerShell 在包含 `compose.json` 的目录运行。

```powershell
.\Start-Demo.ps1
```

脚本核对镜像身份，按需校验并加载预制镜像，然后打开已准备好的试剪任务。可以加 `-Port 18181` 更换端口，或加 `-NoBrowser` 只打印地址。

Windows 和 Linux 都可以在解压目录直接使用 Docker 命令。

```sh
docker image load -i livecut-demo-image.tar.gz
docker compose -f compose.json up --no-build
```

等终端打印 **Open the demo**，打开后面的完整链接进入准备好的试剪任务。工作台的默认地址是 [127.0.0.1:18180](http://127.0.0.1:18180/)。如果端口被占用，启动前设置环境变量 `LIVECUT_DEMO_HOST_PORT`。

在工作台点 **查看示例剪辑**，勾选「改了前缀为什么会失效」。依次点 **保存方案**、**确认所选目标**、**生成独立 MP4**，到「成片与字幕」下载 MP4。候选来自预置的合成课程，体验过程无需模型密钥。

演示素材、任务和成片使用容器的临时存储。先下载需要保留的 MP4。如果 Compose 仍在前台运行，可按 Ctrl+C 停止。再在同一目录运行以下命令移除演示容器。

```sh
docker compose -f compose.json down
```

在 Linux 运行 `sha256sum -c SHA256SUMS` 可核对下载文件。Windows PowerShell 可用 `Get-FileHash -Algorithm SHA256 livecut-demo-image.tar.gz`，将结果与 `SHA256SUMS` 对照。`build.json` 记录构建提交和镜像身份，`dependency-inventory.json` 记录镜像中的依赖版本和可定位的源码或许可元数据。将下方的 `IMAGE_FROM_BUILD_JSON` 替换为 `build.json` 的 `image` 值，可以重新生成同一清单。

```sh
docker run --rm -i --network none --pull never --entrypoint /app/.venv/bin/python IMAGE_FROM_BUILD_JSON - < demo-image-inventory.py
```

## English

This bundle requires an x64 computer with a Linux/amd64 Docker engine and Docker Compose. On Windows, use Docker Desktop in Linux container mode. The workbench image is included. If the pinned public MySQL image is missing locally, Docker downloads it on first start.

On Windows, extract the bundle and run this in PowerShell from the directory containing `compose.json`.

```powershell
.\Start-Demo.ps1
```

The script checks the image, loads it if needed, and opens the prepared editing job. Use `-Port 18181` to set a different port, or `-NoBrowser` to print the URL only.

On Windows or Linux, you can also run the Docker commands directly from the extracted folder.

```sh
docker image load -i livecut-demo-image.tar.gz
docker compose -f compose.json up --no-build
```

Wait for **Open the demo** and open the full URL shown to go straight to the prepared editing job. The workbench defaults to [127.0.0.1:18180](http://127.0.0.1:18180/). If that port is in use, set `LIVECUT_DEMO_HOST_PORT` before starting.

Select **查看示例剪辑** (view sample cut) and tick **改了前缀为什么会失效** (why changing the prefix invalidates the cache). Select **保存方案** (save), **确认所选目标** (confirm), and **生成独立 MP4** (export), then download the MP4 under **成片与字幕** (clips and captions). The candidates come from a prepared synthetic lesson. This demo runs without model keys.

The demo stores its media, jobs, and exports in temporary container storage. Download any MP4 you want to keep. If Compose is running in the foreground, press Ctrl+C. Then run this command from the same directory to remove the demo containers.

```sh
docker compose -f compose.json down
```

On Linux, run `sha256sum -c SHA256SUMS` to verify the files. On Windows PowerShell, run `Get-FileHash -Algorithm SHA256 livecut-demo-image.tar.gz` and compare the result with `SHA256SUMS`. See `build.json` for the source commit and image ID. `dependency-inventory.json` records installed versions and available source and license metadata. To regenerate it, replace `IMAGE_FROM_BUILD_JSON` with the `image` field.

```sh
docker run --rm -i --network none --pull never --entrypoint /app/.venv/bin/python IMAGE_FROM_BUILD_JSON - < demo-image-inventory.py
```
