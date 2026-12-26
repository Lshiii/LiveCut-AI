# 视频分析结果契约

[stage-wakeup.schema.json](./stage-wakeup.schema.json) 定义 Kafka 的可合并阶段唤醒提示。它不含执行凭证；READY 与 CAPACITY_RELEASED 均通过原 Java ready/claim 协议重新核对。事务 Outbox、至少一次投递和消费恢复见 [Kafka 调度](../docs/80-Kafka阶段通知与可靠调度.md)。

## 独立人工原句剪辑

[manual-clip-plan.schema.json](./manual-clip-plan.schema.json)、[列表](./manual-clip-plan-list.schema.json)和[不可变提交回执](./manual-clip-submission.schema.json)定义明确MANUAL_ASR来源的方案、人工修订与创建/新增修订回执。初始人工版为r1，不含模型预算、AI候选分类或自动provenance；三端另核实际ASR范围、完整source、真实canonical hash、当前版本和确认权限。[transcript-range.schema.json](./transcript-range.schema.json)用于创建前只读核对全部区间，句数不从搜索命中结果推断。[人工方案](../fixtures/manual-clip-plan.synthetic.json)、[回执](../fixtures/manual-clip-submission.synthetic.json)、[元数据列表](../fixtures/manual-clip-plan-list.synthetic.json)和[范围](../fixtures/transcript-range.synthetic.json)均为明确合成夹具，hash按公开算法实际计算，不表示真实成片。工作流与验收见[按原句人工剪辑](../docs/71-按原句人工剪辑.md)。

## 全文原句搜索与前后文

[transcript-page.schema.json](./transcript-page.schema.json) 与 [transcript-context.schema.json](./transcript-context.schema.json) 定义原始ASR的只读分页和单句前后文。来源绑定原视频、分析代次和ASR/时间轴摘要；页与上下文都固定同一个source_fingerprint。Schema只校结构，三端另核真实产物、时序、查询回显、实收分页及UTF-16字符预算，不能把摘要当成可信来源或字面搜索当成语义检索。两份[分页夹具](../fixtures/transcript-page.synthetic.json)、[上下文夹具](../fixtures/transcript-context.synthetic.json)完全合成；使用和验收边界见[全文原句搜索](../docs/70-全文原句搜索与回看.md)。

## 已完成MP4交付包

[export-video-package.schema.json](./export-video-package.schema.json) 定义明确选择的同批原MP4交付清单。视频包不设字幕确认门槛，保留合法源修订0和实际区间/文件哈希；编码profile与内部render_mode分开。各文件、选择、时序及旧人工证明仍需程序核验，Schema不是媒体存在或来源可信的证明。[合成夹具](../fixtures/export-video-package.synthetic.json)不是实际成片；操作和资源边界见[批量下载MP4](../docs/69-批量下载已完成MP4.md)。

仅人工来源时增加manual_clip_plan_id，和非空clip_request_id互斥，人工确认修订至少1；旧非人工清单保持原字段形状。关联ID不能替代原人工确认、ASR范围与冻结导出的实际验证。

## 分项证据回答 v1.3

[agent-answer-evidence.schema.json](./agent-answer-evidence.schema.json)约束显式`evidence_mode=structured`的AGENT_EVIDENCE结果。SPEECH/FRAME/SAMPLED_CHANGE/INFERENCE/GENERAL/INSUFFICIENT分项分别绑定本轮原句、画面或明确缺口；正文和引用并集由程序生成，仍受24个原句/12个画面引用上限。前后样本须同一次inspect_clip且精确PTS有序，不能用单图或任意两图冒充操作过程。

[普通分项示例](../fixtures/agent-evidence.synthetic.json)和[附加位置示例](../fixtures/agent-evidence-focus.synthetic.json)完全合成，JPEG/hash仅为格式占位，不表示真实模型效果。Schema不能证明引用语义蕴含，三端另核完整来源、已观察ID、精确时序、UTF-16长度/字符、正文和引用并集；旧1.0/1.1/1.2保留，详见[分项协议与验收](../docs/72-分项证据回答.md)。

## 视频对话历史元数据

[agent-session-history.schema.json](./agent-session-history.schema.json) 定义VIDEO会话的只读分页摘要，只有首问、来源提示和轮数，不含完整回答或转写。摘要不能进入完整Session缓存或用于原提交认领；游标、微秒顺序、跨字段校验与旧服务兼容见[分页历史说明](../docs/68-轻量分页视频对话历史.md)。[示例](../fixtures/agent-session-history.synthetic.json)为合成元数据，不是模型结果。

## 问答学习笔记

[agent-note.schema.json](./agent-note.schema.json) 定义单个成功VIDEO轮次的只读笔记预览，下载ZIP包含Markdown、公开source.json和实际被引用的JPEG。三端另核同源身份、filename与turn绑定、字节上限及生命周期；Schema不能证明内容或图片来源有效。导出不新增模型/ASR请求，不包含原视频和完整转写。见[学习笔记协议](../docs/65-问答学习笔记.md)与[合成预览夹具](../fixtures/agent-note.synthetic.json)。

## 附加画面位置 v1.2

[agent-answer-visual-focus.schema.json](./agent-answer-visual-focus.schema.json) 用于显式携带 `focus_timestamp_ms` 的 AGENT_VISUAL_FOCUS 轮次，旧1.1/1.0保留。1.2的首步必须是用户位置触发的 `USER_FOCUS` 取帧，之后工具才是 `MODEL`；位置、初步参数和真实首帧必须相符。Schema只查结构，三端另外校验位置、真实证据和来源；实际JPEG/PTS/manifest仍沿用视觉链路核验。

位置是查找提示，不代表客户端上传了截图，也不能当作原句剪辑锚点。字段进入本轮指纹、消息、结果与不可变回执；无位置的旧请求不补null、不改原指纹。独立能力端点、预算和恢复见[附加位置协议](../docs/64-附加当前画面位置.md)。[1.2示例](../fixtures/agent-visual-focus.synthetic.json) 为明确的合成协议夹具。

## 视频对话画面观察 v1.1

[agent-answer-visual.schema.json](./agent-answer-visual.schema.json) 仅用于显式 frames 模式的 AGENT_VISUAL 轮次，保留旧1.0协议。原句与视觉证据分别引用；VIDEO 至少有一类真实本轮引用。Schema 限定工具参数、帧元数据和引用结构，Java/Python/前端另外核验实际时间、源 PTS、工具与帧集合、连续 ID、范围及来源，Java/Worker 再核实际 JPEG 字节与 manifest。仅凭 JSON Schema 不能证明模型确实看图或解释正确。

`inspect_frames` 最多4个位置，`inspect_clip` 为12秒内每500ms抽帧，非连续视频或音轨理解；每轮最多32个不同帧、4次工具步骤。视觉模型直接执行本轮决策，全部 completion（含重试/修复）共用本轮请求上限；不同帧数量不是图像 token/金额上限。只读截图端点、独立配置与旧提交兼容见[完整协议](../docs/63-Agent按需画面观察.md)。[共享示例](../fixtures/agent-visual.synthetic.json) 是合成协议样例，其哈希不代表真实媒体。

## 视频对话 Agent v1.0

[agent-answer.schema.json](./agent-answer.schema.json) 定义独立会话轮次的回答、原句引用、工具轨迹与来源身份。JSON Schema 检查固定结构；Java/Python 另行核验本轮实际观察、唯一源顺序、原文与毫秒时间、工具连续步骤、允许的来源及主模型。VIDEO 必须有原句引用，GENERAL/INSUFFICIENT 可无引用；只有实际调用 search_transcript 才记录检索模式。剪辑建议为纯文本，不能自动改审核或导出。接口、限制与恢复见[视频对话 Agent](../docs/45-视频对话Agent.md)。

视频对话提交结果可按原 Idempotency-Key 只读查询，返回既有 Session / Turn 形状，不增加 Worker 字段。仅明确的业务不存在允许原 key/body 重试；未决本机 entry 不因改问题、预算或跨页面操作而覆盖。两个查询路由、旧槽迁移和恢复边界见[视频对话提交结果核对](../docs/62-视频对话提交结果核对.md)。

## 普通分析的准备产物复用

`POST /api/jobs/{id}/resume-from-asr` 为已完成 MEDIA/ASR 的 topics 任务建立独立新轮次。公开快照的可选 `resumed_from_job_id` 表示来源；私有 `preparation_reuse` 只随认证 claim 下发，结构见 [preparation-reuse.schema.json](./preparation-reuse.schema.json)。Worker 另行核验源与目标身份、manifest、路径和字节哈希，失败不回退付费 ASR。完整状态、预算与并发约束见[执行说明](../docs/40-普通分析复用转写重新执行.md)。

`POST /api/jobs` 可显式提供顶层 `subtitle_srt`。Java 冻结 `transcript_source=uploaded_srt_v1`、原始 UTF-8 文件的 `subtitle_sha256` 和零 ASR 额度，并将规范化原句与当前视频摘要绑定。只有协议 12 的直接 ASR 领取返回 `imported_subtitle_cues`。协议 13 处理新 SRT 任务的 MEDIA，以及无音轨 SRT 源的 MEDIA/ASR 复用。无音轨时已核验的 `media_info.audio_codec` 为 JSON null，清单省略 `audio` 文件。字幕正文随标准转写产物发布，创建回执与 Kafka 唤醒只传任务身份或元数据。 [已有字幕剪辑](../docs/37-按需求检索与剪辑方案.md#从已有字幕开始)

本地转写由 `POST /api/jobs` 的 `config.asr_strategy=local_whisper_v1` 启用，分析模式为 topics。服务端固定 `asr_model=whisper.cpp`、`max_asr_submissions=0`，使用仅限 ASR 的 Worker 协议 32。`GET /api/job-capabilities/local-whisper` 用 `local_whisper_supported` 和 `worker_protocol` 声明协议，用 `worker_available` 表示是否有在线兼容 Worker。旧 Worker 仍可处理该任务的其他常规阶段。ASR 完成须一并提交标准转写和运行证明，Java 核对原音频、转写、模型摘要及每句时间边界。话题分析和粗剪仍使用独立配置的文本模型。

支持续跑的 Worker 通过 `GET /api/job-capabilities/local-whisper-checkpoint` 核对协议 33。新建本地转写任务时优先冻结协议 33，仅有协议 32 Worker 时仍可新建协议 32 任务。协议 33 每完成一个 15 分钟分段，通过原有认证检查点接口提交连续前缀。Java 校验阶段租约、输入摘要、已发布音频、模型和运行时身份，并核对新增分段的内容与时间范围。重领时只返回已确认的前缀。最终转写须与完整前缀拼接后的原句一致。公开 `asr_chunk_progress` 只提供已保存段数和总段数。协议 32 的已有任务沿用原执行方式。

## 按需求剪辑 v1.0

人工核对批次使用 [clip-manual-review.schema.json](./clip-manual-review.schema.json)。自动 clip-plan 1.0 不变，NEEDS_REVIEW 始终 enabled=false；独立人工集合绑定实际方案、来源、r0 及新修订，确认与导出额外绑定 review_hash。普通保存不继承核对，摘要不授人工权限，Worker 私有 claim 不增加字段。输入幂等、丢回执核对及消费端失效约束见 [人工选用协议](../docs/61-待核对候选人工选用.md)。Schema 检查结构，Java/前端另查整批顺序、UTF-16、摘要和来源。

只读分页历史使用 [clip-request-history.schema.json](./clip-request-history.schema.json)，独立于完整请求快照。摘要仅供浏览与刷新，不包含 ASR、方案、回答引用，也不能作为编辑/确认凭证；同任务 keyset 游标、微秒排序及兼容边界见 [轻量分页历史](../docs/60-轻量分页剪辑历史.md)。

候选生成期间可读取 `GET /api/clip-requests/{id}/progress`。它沿用完整请求的身份、状态、版本、预算和阶段字段，省略原句、方案和确认版本。工作台在新选中请求、手动刷新和发现终态时读取完整详情。字段与整合规则见 [轻量进度读取](../docs/59-按需剪辑刷新与前台恢复.md#候选等待期间的轻量读取)。

分析中的整片粗剪预约使用 `GET /api/jobs/{jobId}/deferred-rough-cut` 读取最近的 `{request}`，无预约时 `request` 为 `null`。同路径的 POST 要求 UUID 格式的 `Idempotency-Key` 及 `instruction`、`max_text_calls`（2～24）、`video_id`、`video_sha256`、`generation`。分析须使用 topics 模式，状态为 `QUEUED`、`RUNNING` 或 `REVIEW_READY`。`POST /api/jobs/{jobId}/deferred-rough-cut/{id}/cancel` 可取消待派发预约。两种写操作均直接返回预约，含以上输入字段及 `id`、`job_id`、`status`、`clip_request_id`、`error_code`。状态为 `WAITING`、`SUBMITTED`、`CANCELLED` 或 `FAILED`。`clip_request_id` 仅在 `SUBMITTED` 时有值，`error_code` 仅在 `FAILED` 时有值。 [派发与恢复](../docs/37-按需求检索与剪辑方案.md#deferred-rough-cut)

新建分析可用 `POST /api/jobs/with-rough-cut` 一并登记整片文本粗剪。请求使用 `Idempotency-Key` 和常规分析的 `video_id`、`config`、可选 `subtitle_srt`，另带 `rough_cut: {instruction, max_text_calls}`。该入口的分析须为 topics 模式，粗剪上限为 2～24 次。分析与预约同事务保存，响应为分析快照。用 `GET /api/jobs/submissions/{key}` 核对原分析，用 `GET /api/jobs/submissions/{key}/rough-cut` 读取该提交关联的原预约 `{request}`。普通分析提交的原预约为 `null`。后续取消或另建预约不会更换原提交关联的预约 ID。

显式传入 `include_queue_reason=true` 时，符合调度条件的 READY 阶段可额外返回 `queue_reason`。未传参数时仍返回原进度结构。 [排队原因](../docs/59-按需剪辑刷新与前台恢复.md#排队原因)

回答引用联动剪辑可在创建请求时携带 `source_answer:{turn_id,utterance_ids}`。Java 冻结的公开 `source_answer` 与私有 claim 的 `clip_request.answer_source` 使用 [answer-source.schema.json](./answer-source.schema.json)，旧普通请求为 null。冻结对象只接受同任务成功 VIDEO 回答的原引用，时间由原 ASR 映射；JSON Schema 之外另查 UTF-16 总长、摘要、顺序及完整原句。锚定使用专用 ANCHOR_CLIP/TEXT，`clip_plan` 仍为 v1.0：旧 answer-source 1.0 保持 anchor-clips-v1，新的 1.1 使用 anchor-clips-v2 与 Worker 协议 5；单目标候选均须完整保留全部锚句。普通请求使用 SEGMENT。对明确要求合成单条成片的新请求，Java 在创建时冻结 output_policy=single_montage_v1，要求 Worker 协议 7，校验 montage-clips-v1 方案恰有一个目标和一个输出。其余普通请求沿用 intent-clips-v1，继续请求继承原策略。恢复、人工修订及验收边界见 [回答原句联动剪辑](../docs/58-回答原句联动剪辑.md) 和 [上下文补全](../docs/82-问答覆盖与锚点上下文补全.md)。

<a id="rough-cut-protocols"></a>

**整片粗剪协议**

整片粗剪显式创建时携带 `output_policy: "whole_video_rough_cut_v1"`，需要至少 2 次文本预算。该模式在请求快照回显并参与幂等判定。私有 claim 携带与转写原句边界核对过的 `topic_hints`，阶段冻结执行协议。协议 10、20 至 27 发布 `rough-cut-clips-v1`，协议 28 发布 `rough-cut-clips-v2`，协议 29 发布 `rough-cut-clips-v3`，协议 30 发布 `rough-cut-clips-v4`。协议 29、30 和 34 的初始方案将相邻原句连续且首尾时间相接的保留区间合并，后续仍可人工拆分。

按需视觉核对显式使用 `output_policy: "whole_video_visual_rough_cut_v1"`，最少三次模型额度。私有 claim 在同一组 `topic_hints` 之外冻结 `visual_model_id`。该阶段同时占用文本和 FFmpeg 容量。一个请求最多预留一次 `clip-vision-<sha256>` 操作，和其他文本调用共用预算。协议 11、14 至 19 发布 `rough-cut-visual-v1`。所有视觉方案均须填入 `provenance.visual_review`。

新请求按下表冻结协议。执行器通过 `GET /api/clip-capabilities/{路径后缀}` 协商，响应仅包含整数 `worker_protocol` 和表中对应的布尔字段。视觉能力取决于服务端配置，执行器也需配置视觉模型。探测旧服务返回 404 时不登记该能力。

| 场景 | 协议及前置能力 | `provenance.prompt_version` | 路径后缀 | 布尔字段 |
| --- | --- | --- | --- | --- |
| 仅用转写 | 34 依赖 30 | `rough-cut-clips-v5` | `whole-video-rough-cut-coverage` | `whole_video_rough_cut_coverage_supported` |
| 本地索引粗剪，可从完整转写直接选段 | 37 依赖 34 | `rough-cut-clips-v6` | `whole-video-rough-cut-indexed` | `whole_video_rough_cut_indexed_supported` |
| 本地索引粗剪，支持自然时长要求 | 39 依赖 37 | `rough-cut-clips-v7` | `whole-video-rough-cut-editorial` | `whole_video_rough_cut_editorial_supported` |
| 本地索引粗剪，配对讲解和演示 | 40 依赖 39 | `rough-cut-clips-v8` | `whole-video-rough-cut-demonstration` | `whole_video_rough_cut_demonstration_supported` |
| 视觉核对，无可用 OCR 文字 | 35 依赖 18 | `rough-cut-visual-v2` | `visual-rough-cut-duration` | `visual_rough_cut_duration_supported` |
| 视觉核对，有同源 OCR 文字 | 36 依赖 19 和 35 | `rough-cut-visual-v2` | `visual-rough-cut-screen-duration` | `visual_rough_cut_screen_duration_supported` |

快速粗剪的索引构建和时间线使用分析协议 38，不消耗章节模型预算。`GET /api/job-capabilities/quick-cut` 检查是否有同时支持 37、38 的在线通用执行器。Java 按 40、39、37 的顺序选择在线执行器支持的最新文本策略。V69 到 V71 中，37、39 和 40 只能用于 `CLIP_REQUEST` 的 `SEGMENT`。详见[快速粗剪](../docs/37-按需求检索与剪辑方案.md#quick-cut)。

数据库迁移 V68 和 [阶段通知](./stage-wakeup.schema.json) 将协议 34 限定于 `SEGMENT`，35、36 限定于 `VISUAL_ROUGH_CUT`。协议 31 至 33 仍只用于 ASR。Java 按原阶段协议校验提示版本，旧请求重试和显式继续均不自动升级。

两种策略均只发布一个 `montage` 目标和一条输出。协议 34 至 36 使用同一套复合时长解析规则，初始自动区间的毫秒总和不能超过已识别的 `constraints.max_duration_ms`。Worker 根据原要求中的明确排除词检查自动选段，限时短版漏掉同一目标的主方案引用时，不能仅凭模型自报 `FOUND` 通过。原句覆盖校验不能证明讲解语义完整。 [排除词、时长与分阶段升级](../docs/37-按需求检索与剪辑方案.md#rough-cut-coverage)

只有协议 19 和 36 的私有 `clip_request` 包含 `screen_context`，复用 [画面文字定位契约](./agent-answer-evidence-screen.schema.json#%24defs/screenContext)的 `$defs.screenContext`。阶段输入摘要绑定完整描述和来源。领取验证冻结描述，Worker 在规划前校验源文件。继续执行只接受原描述。损坏的发布产物会返回 `CLIP_SCREEN_SOURCE_INVALID` 或使 Worker 在模型调用前报告任务失败。公开方案和 Kafka 唤醒消息沿用原结构。

协议 15 至 19、35 和 36 对照两个候选时还填入 `provenance.visual_comparison`。首选和备选对应同一个问题，各有独立、互不重叠并按原句对齐的源区间。两组有证据时，各有两帧，并依次使用 `f0001` 至 `f0004`。两组均不可用时没有帧。`visual_review` 必须与 `selected` 指向的观察结果相同。

协议 16 起，`visual_review.candidate` 可用于核验已保留的讲解，成片沿用原先核定的保留区间。协议 17 至 19、35 和 36 的单组核验窗口可落在同一条超过 15 秒的冻结原句内部。有截图时，初稿必须完整保留核验窗口所在的一个片段。剪点仍按原句边界校验。Java 核对各组最长 15 秒的源区间、帧的有理数源时间及其 JPEG 文件。只有存在同阶段成功的视觉调用记录才能发布截图。截图从 `GET /api/clip-requests/{id}/visual-frames/{frameId}` 获取，后续人工修订保留自动稿的原始核对证据。

新纯文本问答可显式提交 `qa_policy=coverage_v1`，绑定 Worker 协议 6 和 `video-agent-coverage-v1`。公开结果保持 1.0 正文/引用/工具轨迹形状，内部覆盖检查不加入公共矩阵；旧没有策略的提交仍使用 `video-agent-v1`。Java/Python/前端按冻结 owner 策略核对 prompt，不能只凭结果自报版本放行；新旧请求指纹和缓存隔离。

独立请求方案使用 [clip-plan.schema.json](./clip-plan.schema.json)，不覆盖原话题预测与审核修订。每个目标一个输出，包含有序的多个源区间、证据和排除原句。JSON Schema 检查结构；Java 与 Python 另行核验来源哈希、目标完整覆盖、语句存在与顺序、时间映射、区间不重叠和排除证据互斥。自动方案所有输出初始不勾选，只有 FOUND 可人工启用；确认版本才能导出。接口及边界见 [按需求检索与剪辑方案](../docs/37-按需求检索与剪辑方案.md)。

请求快照可包含 `resumed_from_request_id`，仅表示继续操作创建的新请求与旧请求的关系，不反写剪辑方案的 request_id。取消和继续的状态、幂等、来源核验及计费边界见[协议](../docs/39-剪辑请求取消与继续.md)。旧快照缺少该字段仍合法。

## 执行器状态与领取协议

执行器注册、独立心跳、停机、带会话的领取及公开容量快照见 [执行器感知与资源调度](../docs/36-执行器感知与资源调度.md)。该协议补充执行控制，不修改历史分析结果、人工修订或导出契约。

## 话题解析 v1.0

新任务使用 `analysis_mode=topics` 和独立的 [topic-analysis-result.schema.json](./topic-analysis-result.schema.json)。每段包含标题、摘要、关键词、首末语句 ID、完整语音证据及原视频毫秒边界；不生成商品字段。程序要求核心语句完整、连续、按源顺序分配，时间由首末源语句映射。

话题审核使用 `/api/jobs/{id}/topic-review`。初始段落均未勾选，人工修改写入独立修订；确认后才允许导出。人工时间不要求仍落在自动预测语句边界，但必须在源视频范围内，所选段落不可重叠。完整行为见 [当前需求与验收](../docs/32-通用视频话题解析.md)。

## 历史无清单商品分析 v2.0

输入不要求商品清单或 SKU。products 是从视频中发现的商品类别/可辨识款式，product_id 仅在本次任务有效。identity_granularity=category 不能解释为外部 SKU 已核验。

analysis-result.example.json 完全合成，不对应真实录像、真实模型结果或实际帧文件。第一、第三段属于同一产品并保留两个区间；第二段身份模糊。

review_status 固定 DRAFT。review_required 仅代表审核优先级；false 仍需要用户确认后才能正式导出。人工审核快照另存，不反写自动预测。

livecut validate-result 同时运行 JSON Schema 与业务校验：

- 全局整数毫秒和半开区间；0 <= start < end <= duration，帧时间小于 duration。
- ID 唯一，语句、帧、产品引用存在；identified 的 product_id 在候选及 products 中。
- 自动边界引用 ASR 语句并映射；证据语句有序且在片段内。
- ambiguous/unknown、混合内容、音画冲突有相应审核原因。
- supported/conflict 有清晰视觉观察；未视觉校验不伪造一致性。
- 正式讲解区间不得非法交叠；明确标记的未决候选可以保留。
- 空 products/segments 合法，表示没有发现可定位商品，不代表测试成功。

帧可处于 manifest 许可的边界采样范围，校验器不会凭空固定窗口。结构校验不证明模型识别正确或媒体存在。

运行（仓库根目录）：

```powershell
uv sync --dev
uv run livecut validate-result contracts/analysis-result.example.json
uv run livecut validate-dataset fixtures/dataset.example.json --metadata-only
uv run pytest worker-python/tests/test_contracts.py worker-python/tests/test_inputs.py
```

数据集示例的媒体路径为占位。去掉 --metadata-only 后会检查本地文件，不能把元数据模板当真实素材验收。

## 独立定位参考

`caption-review.schema.json` 定义独立成片字幕修订：绑定导出/成片/转写 hash 和冻结 parts，时间为成片相对毫秒；不可变 partial 标记与明确 reviewed 状态推导 requires_review。保存只接收 id/start_ms/end_ms/text/reviewed，确认后才能交付。格式、下载和素材包协议见 [字幕校对与素材包](../docs/47-字幕校对与素材包.md)。该字幕为句级源 EDL 映射，不代表词级或实测接缝 PTS。

`localization-annotation.schema.json` 定义无 SKU 的离线参考标注，要求实际源 SHA256、时长、原场次、明确的标注范围和来源声明。`fixtures/localization-annotation.synthetic.json` 仅用于合成手算验证；旧 `annotation.example.json` 的空模板仍不代表背景。

`livecut evaluate-localization` 对未经人工修改的 DRAFT 预测做来源绑定及一对一定位评测；没有参考时使用 `livecut audit-localization`，不会输出质量分数。完整命令和部分标注口径见 [离线定位评测](../docs/23-离线定位评测与证据审计.md)。

`agent-evidence-reference.schema.json` 用于离线 Agent 证据覆盖评测：冻结单个问题及视频/转写来源，列出 ASR 组内可选原句或 FRAME 半开时间窗。未标注模板不产生覆盖率，辅助开发参考不能提升为独立人工测试参考。`livecut evaluate-agent-evidence` 复用既有 1.0～1.5 回答校验，分开轨迹取得与引用用途，不评分语义或修改原结果。合成运行示例位于 `fixtures/agent-evidence-evaluation/`，完整参数与文件核验边界见 [评测指南](../docs/79-Agent必要证据覆盖评测.md)。

## 确认字幕烧录输入 v1

[caption-render-spec.schema.json](./caption-render-spec.schema.json) 定义独立派生 EXPORT_CLIP 的小型冻结输入，包含已验证 clean MP4、确认字幕修订与 cues 文件、固定字体、样式和输出几何。canonical hash 绑定 claim、checkpoint 与新 captioned_export manifest；旧 reviewed_export 分支继续保持。本文 Schema 检查结构，三端另核验来源/相对 key/真实字节哈希、时序、非重叠、允许的固定参数与租约。API、进度及验收见 [带字幕成片](../docs/49-带字幕成片导出.md)。

字幕渲染专用 [cues 文件](./caption-render-cues.schema.json) 与 [公共快照](./caption-render.schema.json) 分别约束纯文本输入和独立状态；示例 fixtures/caption-render.example.json 完全合成。UTF-16/UTF-8字节限制、半开区间非重叠、URL与本记录ID绑定及进度不回退仍需业务校验。

`PORTRAIT_BLUR_720` 为固定 720×1280 的[竖屏柔化背景](../docs/50-竖屏柔化背景.md)扩展；新枚举进入原有冻结哈希，旧普通竖屏保持补黑。新旧 Worker 需要协调发布。

## 回答前原句预查 v1.4

[agent-answer-evidence-speech.schema.json](./agent-answer-evidence-speech.schema.json) 定义显式 `speech_lookup_v1` 的分项回答：首个模型请求前执行一次本地预查，记录真实 `EVIDENCE_POLICY` 步、有限范围、完整原句 ID 与裁剪状态。它使用执行协议 2，原 [1.3](./agent-answer-evidence.schema.json) 保持不变。Schema 之外还须核对 owner / source / 预查参数、最近原句与半开时间距离、UTF-16 限额、实际入模与引用并集；不能把合法引用当作语义支持或完整回答证明。接口、版本隔离和恢复规则见[回答前原句预查](../docs/74-回答前原句预查.md)；[共享夹具](../fixtures/agent-speech-lookup.synthetic.json) 为明确的合成协议数据，不包含真实模型效果。

## 按画面文字定位 v1.5

[agent-answer-evidence-screen.schema.json](./agent-answer-evidence-screen.schema.json) 定义独立 `screen_search_v1` / 协议 4：本轮公开 OCR 来源、MODEL 复合工具及 `screen_searches` 回执。私有 claim 描述放在 `$defs.screenContext`，公开响应不包含路径或 run token。Schema 检查结构，三端另核验 UTF-16、确定性 AND 查询、来源、实际 PTS、工具步、帧映射与分项并集；前端不假称重算完整 OCR 索引。协议与验收状态见[功能说明](../docs/78-Agent画面文字定位.md)。[共享夹具](../fixtures/agent-screen-search.synthetic.json) 明确为合成索引与协议样例，不能当作真实图像、回答效果或完整来源验收。
