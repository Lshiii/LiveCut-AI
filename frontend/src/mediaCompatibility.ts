/** Static examples only: never interpolate uploaded names, paths, or worker messages. */
export const WORKBENCH_MP4_COMPATIBILITY_HINT = '工作台要求 MP4 容器、1 条 H.264 视频，音轨若有须为 AAC 且最多 1 条。内封字幕不会自动用于分析，请另选匹配的 SRT 或 WebVTT。'
export const WORKBENCH_MP4_CONVERSION_COMMAND = "ffmpeg -n -i 'input.mp4' -map 0:v:0 -map '0:a:0?' -sn -dn -c:v libx264 -pix_fmt yuv420p -c:a aac -movflags +faststart 'compatible.mp4'"
export const WORKBENCH_MP4_CONVERSION_NOTE = '安装 FFmpeg 后，在 PowerShell 或 macOS、Linux 终端运行。将 input.mp4 换成原片路径，compatible.mp4 换成新文件的路径。示例保留第一条视频和可选的第一条音轨，已有同名输出时会停止。'

const failures: Record<string, { title: string; detail: string; conversion: boolean }> = {
  UNSUPPORTED_MEDIA: {
    title: '原片编码或轨道配置不受支持',
    detail: '文件名为 MP4 不代表编码兼容。HEVC/H.265 视频、非 AAC 音轨或多条音视频轨道都可能触发此错误。',
    conversion: true,
  },
  UNSUPPORTED_TIMELINE: {
    title: '原片音画起点不符合要求',
    detail: '当前流程要求容器、视频和音频具有已知的共同零起点。请按共同时间基准重新导出并核对音画同步，分别清零音画时间可能改变它们的相对位置。',
    conversion: false,
  },
  NO_AUDIO: {
    title: '原片没有可转写的音轨',
    detail: '请选择带原声的视频。无声素材可为同一原片选用匹配的 SRT 或 WebVTT 后新建分析，转码无法补出缺失的讲话。',
    conversion: false,
  },
  TOOL_NOT_FOUND: {
    title: '执行器缺少媒体处理工具',
    detail: '请检查运行该任务的 Worker 是否能启动 FFmpeg 和 ffprobe。修复执行环境后再重试，本机浏览器能够播放不能替代这项检查。',
    conversion: false,
  },
}
const unreadable = {
  title: '无法读取完整的视频信息',
  detail: '执行器未能读取有效媒体信息。请核对文件是否完整并在本机播放；原片可正常解码时，可尝试另存为兼容 MP4。',
  conversion: true,
}
const preparation = {
  title: '视频预处理未完成',
  detail: '现有错误码不足以确定具体编码或故障原因。请检查原片完整性及 Worker 的 FFmpeg、ffprobe 执行记录；原片可正常解码时，可尝试兼容转码。',
  conversion: true,
}
for (const code of ['INVALID_MEDIA', 'PROBE_FAILED']) failures[code] = unreadable
for (const code of ['TRANSCODE_FAILED', 'OUTPUT_VALIDATION_FAILED', 'WORKER_EXECUTION_FAILED', 'MEDIA_FAILED']) failures[code] = preparation

export function mediaCompatibilityFailure(errorCode: unknown, stageType?: string) {
  return stageType === 'MEDIA' && typeof errorCode === 'string' && Object.hasOwn(failures, errorCode)
    ? failures[errorCode] : undefined
}
