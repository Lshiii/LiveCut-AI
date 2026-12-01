# LiveCut AI 浏览器试剪

试用页共用工作台的成片时间轴、区间映射和连续预览逻辑。候选、复核和台词来自固定合成样例。编辑保存在当前页面内存中，刷新会恢复样例。实际 FFmpeg 导出见[免模型密钥演示](../../README.md#免模型密钥演示)。

从仓库根目录构建和预览。第二条命令构建独立页面，第三条用和 GitHub Pages 一样的子路径来浏览。

```sh
npm --prefix frontend ci
npm --prefix frontend run build:demo
npm --prefix frontend run serve:demo -- --base /LiveCut-AI/
```

打开终端打印的本机地址。构建输出在 `frontend/preview/dist`。Pages 构建仅上传这个目录，包含前端静态文件、合成课程和打包依赖的许可声明。

## 重建素材

课程是 25 秒静音画面，字幕已合入视频。生成命令需要 Python 3.11、支持 `drawtext` 和 `libx264` 的 FFmpeg，以及[固定字幕字体](../../scripts/install-caption-font.py)。可以用 `--font` 指定字体文件。

```sh
python scripts/make-browser-preview-media.py
```

修改课程时间或台词时，同步更新 [demoFixture.ts](demoFixture.ts) 和[素材生成脚本](../../scripts/make-browser-preview-media.py)。
