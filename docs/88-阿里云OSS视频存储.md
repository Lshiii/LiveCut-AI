# 阿里云 OSS 视频存储

`LIVECUT_STORAGE_MODE=local` 是默认值，无需 OSS 账号。`oss` 模式把新上传的 MP4 原片和成功交付的 MP4 保存到私有 OSS Bucket。Java 与 Worker 应一起升级；MySQL 和本地共享卷仍是工作台的依赖。已上传的本地视频不会自动迁移，链接导入仍走本地存储。

| 环节 | OSS 模式 |
| --- | --- |
| 上传 | 浏览器按现有接口上传给 Java。Java 验证分片、大小和 SHA-256，写入私有桶后才登记原片。 |
| 剪辑 | Worker 复用本地原片。本地缺少原片时，通过 Java 下载，在临时文件校验长度和 SHA-256，通过后才交给 FFmpeg。 |
| 回存 | 导出 Worker 持有有效租约时提交预发布请求。Java 核对该尝试的清单和 MP4，将成片存到 OSS，再由带租约保护的完成回调发布。上传中断或租约失效不能直接发布。 |
| 播放、下载 | Java 通过同域接口代理 OSS，支持单段 HTTP Range 和拖动进度条。浏览器不需要 OSS 凭证，也不会收到签名地址。 |

## 启用

1. 准备一个专用、私有且从未启用版本控制的标准存储 Bucket，开启阻止公共访问。为 Java 配置只允许该对象前缀 `oss:GetObject`、`oss:PutObject` 的 RAM 身份。应用不会自行创建或清理 Bucket。`PutObject` 使用 `x-oss-forbid-overwrite`，阿里云对开启或暂停版本控制的 Bucket 不执行这条限制。[PutObject 文档](https://www.alibabacloud.com/help/en/oss/developer-reference/putobject)
2. 在实际的 `infra/.env.workbench` 或本机 `.env.java` 中添加以下配置。Docker 可在 `infra/.env.workbench` 中设置 `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET`，STS 凭证另设 `OSS_SESSION_TOKEN`；本机脚本从启动它的进程环境继承这三个凭证变量。配置文件不要提交到 Git。Java 使用 OSS SDK 签名 V4，未配置 Endpoint 时使用同地域的 HTTPS 公网端点；同地域的阿里云服务器可指定该地域的内网 Endpoint。

   ```dotenv
   LIVECUT_STORAGE_MODE=oss
   LIVECUT_OSS_REGION=cn-hangzhou
   LIVECUT_OSS_BUCKET=your-private-bucket
   LIVECUT_OSS_PREFIX=livecut
   # LIVECUT_OSS_ENDPOINT=https://oss-cn-hangzhou.aliyuncs.com
   ```

3. 重建并启动 Workbench 和 Worker。Compose 只向 Java 容器传 OSS 凭证；Worker 只需要 `LIVECUT_STORAGE_MODE=oss` 和现有的内部 API 配置。独立运行 Worker 时，也要传 `LIVECUT_STORAGE_MODE=oss`。

   ```bash
   docker compose --env-file infra/.env.workbench -f infra/compose.workbench.yml up -d --build
   ```

4. 上传 MP4，分析后创建剪辑要求，核对并导出。桶中会看到 `livecut/videos/<video-id>.mp4` 与 `livecut/exports/sha256/<sha256>.mp4`；前缀随配置变化。使用网页「预览成片」验证播放、定位和拖动。验证时可在独立测试目录临时移走本地原片或成片，确认由 OSS 提供内容。

## 部署边界

- 现有上传仍通过 Java，未实现浏览器分片直传。Docker 工作台默认分片上限 2 GiB；OSS 模式受服务端单次 `PutObject` 约束，最多 5 GiB。保留足够磁盘供合并、复用和导出。
- 本地共享卷继续保存转写、导出清单和供字幕衍生、ZIP 等操作读取的成片副本。OSS 不是整套数据备份。切换模式或更换 Bucket、前缀之前保留原有数据和配置；已登记为 OSS 成片的交付仍需要原配置。
- 上传失败或取消可能留下未被业务数据库登记的私有对象。可通过 Bucket 清单对照数据库后清理；不要直接给整个生产前缀设置短生命周期。
- 当前 Docker 工作台绑定本机。若要给多名用户开放公网，仍需部署带登录和访问控制的入口；私有 Bucket 无法替代工作台的用户隔离。
