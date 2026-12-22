# 剪序 P1 开发进度

## 1. 当前总目标

用户对本次仓库交付的要求原文如下。

> 提交到[https://github.com/Tomato-O-o/-.git](https://github.com/Tomato-O-o/-.git) 每次开始修改前和完成一个阶段后，更新仓库根目录的 CODEX_PROGRESS.md 并 commit + push 到当前工作分支，不要直接改主分支。格式固定为：
>
> 1. 当前总目标（必须原样对齐用户需求，不得自行缩水）
> 2. 问题根因分析（不要只写表象）
> 3. 本次计划/已修改的文件与模块，以及是否影响其他联动逻辑
> 4. 明确没有修改或暂缓的部分（如有风险必须写出）
> 5. 自测结果（跑了什么命令、通过或报错了什么）
> 6. 下一步计划
>
> 如果发现实际根因和原计划不一致，或需要扩大改动范围，先更新该文件并停下来等我确认，不要擅自绕过或只打局部补丁。

本次提交对应的产品需求沿用用户原话。

> 按这份V2.0开发需求规格书，开工。
>
> 这个组合剪辑的思路可以应用到其他商品上，不要只针对我实测的这几个商品做优化，要让剪序自己判断哪些素材可以组合使用。
>
> 不要你帮忙处理 要程序自己可以处理
>
> 不要绑定视频，素材对都能用
>
> ？大哥 我选了葱油面，又这样，不要正对某一个商品做单独的调整

## 2. 问题根因分析

- 本机 1.0.21 已安装，开发源码目录未受 Git 管理。远端没有分支或提交，无法在已有工作分支上做增量提交。以当前开发源码为首次版本快照，GitHub 自动将首个收到开工记录的 `codex/jianxu-p1` 设成了默认分支。保留其开工记录，从 `bb26533` 单独切出 `codex/jianxu-p1-1.0.21` 作为源码工作分支。
- 旧版把商品的上传尝试和本机剪辑资格放在同一条判断路径。上传待核对时提前退出，原片检索和试剪都无法继续。旧匹配还把历史商品编号当成原片独占条件，导致同款不同编号的商品漏掉可用素材。
- 旧选片只优先看主图相似度，剪辑时又可能把使用场景中频繁出现的食物误当成商品。1.0.21 已把本机试剪与上传权限分开，并在选片前对照原片品名、口播、字幕、形态及画面。

## 3. 本次计划/已修改的文件与模块，以及是否影响其他联动逻辑

本阶段为剪序 1.0.21 的首次源码入库。开工记录已在工作分支提交并推送，提交号为 `610156d`。本阶段更新本文件、补充 `.gitignore`，同时纳入以下既有模块。导入版本快照期间未改动业务代码。

- `desktop/main.cjs`、`desktop/matches.cjs`、`web/assist.js`、`web/assist-cut.js`、`web/guanghe.html`、`web/guanghe.css` 负责选品、试剪、上传限制与页面状态。待核对的上传记录仍然限制上传，本机可以继续找素材和试剪。
- `app.py`、`material_match.py`、`related_preview.py`、`editorial.py`、`scene_mix.py`、`mix_preview.py` 负责按选品核验原片、复用、组合及试剪。保留商品形态、授权、历史禁用和冲突检查，选品试剪不新增绑定。
- `stock_plan.py`、`stock_queue.py`、`stock_worker.py`、`p0_mvp/`、`p1/` 连接镜头索引、预生产和成片检索。同期纳入其他引擎及界面源码、`installer/`、依赖清单、项目说明、启动脚本和测试。
- `.gitignore` 排除本机运行和交付数据。此次仅提交源码及配套文件，未改安装目录、发布状态或上传凭据。

## 4. 明确没有修改或暂缓的部分（如有风险必须写出）

- 未创建或修改 `main`。默认分支 `codex/jianxu-p1` 只保留首次开工记录 `bb26533`，源码位于独立工作分支。未合并、发布、上传视频或操作店铺。
- 未提交素材、演示媒体、成片、用户数据、复核与上传记录、登录会话、密钥、本机模型、依赖目录或安装包。部分路径和测试依赖本机目录及演示视频，例如 `demo/01-外观.mp4`。未在无本机资源的全新环境中验证安装。
- 此前 1.0.21 隔离试剪用 4 条原片导出 1 条预览。多轮重新选镜耗时约 4 分钟，部分镜头放大过多，未通过本机初检。保留该限制。P1 整体需求和平台真实通过率仍待验收。

## 5. 自测结果（跑了什么命令、通过或报错了什么）

以下验证在已有本机依赖的开发目录运行。

- `git ls-remote --symref origin HEAD 'refs/heads/*'` 核对工作分支开工记录已到远端，默认分支停在 `bb26533`。
- `python -m unittest test_picker_p1 test_sku_match test_material_match test_guanghe_stage test_guanghe_review test_desktop_films test_editorial test_product_labels test_autocut test_preview test_smart_pick test_reel_guard p1.test_pilot test_context_p1 test_scene_mix test_stock test_related_preview` 使用本机 Python 3.12 并加载项目依赖目录，141 项通过。测试期间出现 FastAPI 测试客户端弃用提示、音频识别和无效视频样本警告，无失败项。
- `node --test --test-reporter=dot desktop/assist-cut.test.cjs desktop/audit-monitor.test.cjs desktop/local-update.test.cjs desktop/matches.test.cjs desktop/startup.test.cjs desktop/test.cjs desktop/works.test.cjs` 48 项通过。
- 对 `git ls-files` 列出的 58 个 JS 和 CJS 文件逐一执行 `node --check`，全部通过。用 Python `compile()` 检查 179 个 Python 文件、`json.loads()` 检查 6 个 JSON 文件，均通过。
- `git diff --cached --shortstat` 在本文件更新之前显示 322 个新增文件。扫描清单中的二进制、体积及常见凭据特征，人工核对匹配项，未发现实值密钥或会话。用 `git check-ignore` 验证本机模型、数据库目录、日志、成片与环境文件等排除规则。
- `git diff --cached --check` 返回 2，36 个已有文件末尾多出空行。为保留原始源码格式，本次未批量修改。没有其他类型的空白错误。

## 6. 下一步计划

推送本阶段源码后，核对工作分支远端提交、默认分支位置和本地状态。以后每次改动前和阶段结束时按这六节更新本文件并提交、推送到当前工作分支。若实际根因变化或需要扩大范围，先更新、提交并推送本文件，停下等待用户确认。
