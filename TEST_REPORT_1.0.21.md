# 剪序 1.0.21 阶段验收报告（脱敏版）

基线 88928bf，分支 codex/jianxu-p1-1.0.21，登记和测后记录为 8e752a2、880e10b。结论为**不通过**。26 项中 6 通过、11 不通过、9 部分验证。部分验证不计通过。仅复核已执行的记录。素材、路径、账号、店铺、商品和任务编号、会话、原始日志均留在本机。

## 1. 场景明细

| ID | 实际输入 | 预期 | 实测结果 | 状态 |
|---|---|---|---|---|
| A-01 | C01–14，同参数 5 个食品目标 | 至少 3 类均可匹配和规划，无单商品特判 | 5 个商品 × 14 条真实片，4 组能出计划，饼干组 0 条。商品专用判断仍存在。食品多类加杯具技术片，未把测试外推到全行业。 | 不通过 |
| A-02 | C16、17，同形红蓝标，双参考图 | 同款召回，异款不串用，不确定可复核 | 红蓝标同杯正反 4 对。串款 0，对应款 2/2 也被排除。参考图来自各自首帧，连同源参考图都不能识别。 | 不通过 |
| A-03 | C01–04，面条和配菜占画面大部 | 背景不被选作主品，误召回可定位 | C01–04 对面条、拌面均为 False，酱料命中。成片前六镜面条主导，第七镜才看清酱瓶。未覆盖路人及独立杂物场景。 | 部分验证 |
| A-04 | C15 清晰对 C26 小主体、遮挡、过曝、抖动和模糊 | 剔除严重干扰段并展示低分原因 | 清晰 C15 对 C26 比较 5 帧选 C15。C26 强制剪辑仍有遮挡、过曝和模糊，程序未输出完整逐帧扣分和剔除原因。 | 部分验证 |
| A-05 | C27 黑屏、C28 纯品名文字、C29 色卡 | 无主体明确拒绝，不入选 | 黑屏 C27 错分，纯字 C28 误命中，空色卡 C29 待确认。选材准入不等于已入队、成片。 | 不通过 |
| B-01 | 禁外联，空库 C15 与已索引 C01–04 | 本机导入、匹配、剪辑、导出不中断 | 禁外联，普通编辑从空库导入、视觉匹配到真实导出，C15 产生 5 秒 MP4。模型取本地已安装文件。选品入口另跑 4 源预览，复用了索引。 | 通过 |
| B-02 | 全新 Electron 会话与无 Cookie 编辑请求 | 未登录也能编辑，不循环要求登录 | 新 Electron 数据目录和无 Cookie 的本机 API 会话可编辑。没有清空在用账号，未在完整未登录的正式主进程走光合选品闭环。 | 部分验证 |
| B-03 | 模拟上传 500、429、超时，并发 C21 渲染 | 上传失败隔离，重试可对账，本地剪辑不受影响 | 上传桥接接本机 HTTP 500、429、超时，每类一次，二次请求受阻，3 路本机渲染同时完成。模拟表单、草稿及占位，未验证跨进程真实持久化后重试。 | 部分验证 |
| C-01 | C18–21 横屏、竖屏、方形混排 | 3:4 主体完整，无明显拉伸和失控黑边 | 横、竖、方混排成 3:4。逐镜三帧未见明显变形和黑边，蓝灰填充来自输入。 | 通过 |
| C-02 | C18 480p、C19 720p、C21 升采样 UHD | 低清不盲目放大，高码率不崩溃 | 480p 放大 3 倍，拉普拉斯方差 145.83 → 9.97。720p 及高码率 4K 均可解码。4K 测试片由低分辨率升采样，无法评价原生 4K 纹理。 | 不通过 |
| C-03 | C22–25 左右上下贴边 | 核心未切断且偏移可查 | 侧边偏移 0.125 / 0.875，仍截断杯身或杯盖。上下方向本组无同类问题。 | 不通过 |
| C-04 | 所有独立输出，含 8 镜业务预览 | 限制倍率，记录最差值 | 主流程 8/8 超过质检线 1.55×，最大 2.55×。技术样本最大 3.00×。未提供旧版同池逐镜结果。 | 不通过 |
| D-01 | C01、C01–04、C01–12，另跑 4 源业务流 | 独立冷跑，按阶段测时并对照约 240 s | 独立进程重解码并重新打分，分阶段见第 5 节。业务链 254.105 秒。未清系统页缓存，未取得三组完整选品冷启动时间。 | 部分验证 |
| D-02 | C21 高码率 3 路渲染，4 任务并发刷新 | 无死锁或泄漏，可记录资源和吞吐 | C21 122729706 字节，技术层 3 路并发，队列 8 个并发刷新请求形成 4 个任务。非长时稳定性试验，无法判定无泄漏。 | 部分验证 |
| D-03 | 领取后取消、注入超时、渲染中暂停 | 及时停止并清理，队列可继续 | 取消检查在渲染前生效。渲染中暂停后仍完成，未发现可即时取消当前渲染的路径。注入超时后另一项可领取。 | 不通过 |
| E-01 | 空目录、C30 空文件和 C31 截断文件 | 有明确提示且服务存活 | 空目录报告 0 项并拒绝发布，C30/C31 响应体明确错误，服务仍可查询。 | 通过 |
| E-02 | C32 不支持编码、C33 无音轨 MPEG-4 | 坏编码可读报错，静音可合成 | 无音轨 MPEG-4 Part 2 导出成功。zzzz 编码被拒，提示无法解码或时长不符，未具体区分两者。 | 通过 |
| E-03 | C34 0.417 s、C35 1 h、C36 重复 | 有界处理、不崩溃、提示重复 | 超短可导出，1 小时素材在时长检查被拒，副本提示重复。通过仅指边界处理，超短片观感未验收。 | 通过 |
| E-04 | C36 中文空格、C37 超长路径及缺演示片副本 | 路径不截断，缺依赖明确提示 | 中文与空格可读，超长路径直接解码失败。缺演示文件会报错，未见明确跳过。 | 不通过 |
| F-01 | 隔离桌面、真实预生产页、选品状态回放 | 前后台进度和结果可逐项对账 | 真实页面、隔离 Electron、队列和桌面桥接均测试。选品进度采用接口回放，前台和后台不同进程分段验证，未测同一笔从点击选品到后台投产的完整链路。 | 部分验证 |
| F-02 | 隔离服务 1 执行中、1 待排队时强杀 | 重启可恢复或标记失败，数据完整 | 强杀独立服务并重启，前后页面与数据相符，integrity ok。未强杀用户运行的整套桌面应用，未模拟产物已落盘且回执不完整。 | 部分验证 |
| F-03 | 向界面回放上传失败、损坏和超时 | 说明原因与下一步，不暴露内部异常 | 页面可见损坏、上传、超时三种错误，超时仍显示 TimeoutExpired，缺重试指引。错误为回放，未断用户网络。 | 不通过 |
| G-01 | 根目录 50 文件、P1、P0 和独立副本 | 全量发现执行，无隐藏错误或缺项 | 开发环境全量发现 389，1 个错误可单独复现。干净副本另有依赖和数据问题。 | 不通过 |
| G-02 | 根目录、桌面及 Web 的 JS/CJS | 全部测试及语法检查通过 | 根目录 28、桌面 48，语法 58。桌面实际是 6 个通配文件加 test.cjs，共 7 个。 | 通过 |
| G-03 | 无历史源码、独立 venv、空桌面缓存 | 编译、干净安装与首次启动均成功 | 两次在线安装超时。离线补齐 Click 8.2.1 后新环境 pip check、服务与首页 200。npm ci 成功，Electron 下载 200 s 超时。 | 部分验证 |
| G-04 | 暂存、工作树、历史导入差异及跟踪文件 | 无尾空行、可疑凭据和违规大文件 | 暂存和工作树差异检查 0。导入历史仍有 36 个文件空行，按当前基线跟踪文件复核。未确认密钥或超大文件。 | 不通过 |

## 2. 固定样本与失败保留

37 个 ID 包含两个故意设置的同字节副本。锁定后和阶段结束逐一核验 SHA256，未剔除或替换失败素材。下表将原负例中损坏文件单列，四列互斥。空目录和独立测试夹具不占样本名额。

| 类别 | ID | 好素材 | 难例 | 负例 | 损坏素材 | 合计 |
|---|---|---:|---:|---:|---:|---:|
| 葱油拌面酱 | C01–C04 | 0 | 4 | 0 | 0 | 4 |
| 苹果干 | C05–C07 | 3 | 0 | 0 | 0 | 3 |
| 陈皮瓜子 | C08–C09 | 2 | 0 | 0 | 0 | 2 |
| 酸枣面 | C10–C12 | 3 | 0 | 0 | 0 | 3 |
| 饼干 | C13–C14 | 0 | 2 | 0 | 0 | 2 |
| 随行杯 | C15–C37 | 3 | 14 | 0 | 0 | 17 |
| 无主体 | C27–C29 | 0 | 0 | 3 | 0 | 3 |
| 损坏 | C30–C32 | 0 | 0 | 0 | 3 | 3 |
| **合计** | C01–37 | **11** | **20** | **3** | **3** | **37** |

C15、19、20 为杯具正例，其余杯具为难例。真实池 70 对中同类入选 12 对，跨类 56 对均未入选。C13、14 品类相符但具体品种证据不足，不能认定为同款漏选。C10–12 无主图。其余入选中最低两帧为 C04 的 0.61814 / 0.58479。C16、17 同源参考各 1.0、互比 0.96975，两款均误排。C28 在内存模拟授权后以两次相同的 0.50362 通过兼容检查，同时被列入库存取材范围，未实际投入生产。相似度不能当作概率。

## 3. 测试发现、异常及对照

运行 `python -B -X utf8 -m unittest discover -s . -p test_*.py -v`。根目录 380 例中 379 通过，P1 的 9 例通过，合计 389 例，1 错误，0 跳过，退出 1。P0 单独 10 例及浏览器脚本通过。根目录 28 和桌面 48 个 JS 测试全部通过，跳过、取消及 TODO 均为 0。58 个 JS/CJS 语法检查和 179 个 Python 编译通过。

### 唯一开发机错误

测试替身只接受一个参数，命中本地视频池时实际入口传入两个。以下仅替换目录前缀，保留全部调用帧、源行、位置和异常名。

```text
ERROR: test_related_avoids_archived_reserved_and_off_topic (test_categories.Categories.test_related_avoids_archived_reserved_and_off_topic)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "<repo>/test_categories.py", line 70, in test_related_avoids_archived_reserved_and_off_topic
    self.assertEqual(categories.related('面条',np.array([[1.,0.]]),4),[info(3)])
                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "<repo>/categories.py", line 196, in related
    rows,features=library.video_pool()
                  ^^^^^^^^^^^^^^^^^^^^
  File "<repo>/library.py", line 610, in video_pool
    info=entry(key,True)
         ^^^^^^^^^^^^^^^
  File "<python>/Lib/unittest/mock.py", line 1139, in __call__
    return self._mock_call(*args, **kwargs)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "<python>/Lib/unittest/mock.py", line 1143, in _mock_call
    return self._execute_mock_call(*args, **kwargs)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "<python>/Lib/unittest/mock.py", line 1204, in _execute_mock_call
    result = effect(*args, **kwargs)
             ^^^^^^^^^^^^^^^^^^^^^^^
TypeError: Categories.test_related_avoids_archived_reserved_and_off_topic.<locals>.info() takes 1 positional argument but 2 were given
```

### 仅恢复 01 后仍有的 8 项

三个副本各执行 `python -B -X utf8 -m unittest discover -v`，均为 389 例，0 跳过，退出 1。无演示素材、模型和历史数据的副本有 1 失败、24 错误。其他演示文件齐全但缺 `01-外观.mp4` 时有 1 失败、15 错误。仅补回 01 后仍有 2 失败、6 错误。后两组均不复制模型或用户数据库。

| 用例全名 | 类型 | 末端异常或断言 |
|---|---|---|
| test_desktop_shots.DesktopShots.test_desktop_search | ERROR | sqlite3.OperationalError，无法打开数据库 |
| test_editor.Checks.test_local_model_and_clip_boundaries | ERROR | FileNotFoundError，缺 models/model.onnx |
| test_picker_p1.PickerRegression.test_proof_is_read_only_and_versioned | ERROR | sqlite3.OperationalError，无法打开数据库 |
| test_scene_detail.SceneDetailTests.test_extra_probe_needs_both_models_and_multiple_frames | ERROR | FileNotFoundError，缺 models/siglip2/calibration.npz |
| test_scene_reuse.SceneReuse.test_compound_actions_need_independent_evidence | ERROR | FileNotFoundError，缺 models/model.onnx |
| test_studio.Studio.test_shelf | ERROR | FileNotFoundError，缺 models/model.onnx |
| test_autoindex.IntakeTests.test_retry_after_model_failure_without_upload_and_no_rights_inference | FAIL | AssertionError，期望 ready，实际 failed |
| test_desktop_films.DesktopFilms.test_mount | FAIL | AssertionError，挂载库期望 200，实际 503 |

副本失败清单按用例合并如下。每列独立记录。

| 用例 | 无演示及模型 | 仅缺 01 的演示组 | 恢复 01 |
|---|---|---|---|
| test_autoindex.IntakeTests.test_backfill_duplicate_renamed_and_concurrent_manual_edit | ERROR | ERROR | 通过 |
| test_autoindex.IntakeTests.test_import_authorization_is_scoped_to_active_videos_in_this_library | ERROR | ERROR | 通过 |
| test_autoindex.IntakeTests.test_retry_after_model_failure_without_upload_and_no_rights_inference | ERROR | ERROR | FAIL |
| test_autoindex.IntakeTests.test_selected_used_and_similar_are_separate | ERROR | ERROR | 通过 |
| test_autoindex.IntakeTests.test_transient_error_only_retries_once | ERROR | ERROR | 通过 |
| test_autoindex.IntakeTests.test_video_only_and_historical_image | ERROR | ERROR | 通过 |
| test_desktop_films.DesktopFilms.test_mount | FAIL | FAIL | FAIL |
| test_desktop_shots.DesktopShots.test_desktop_search | ERROR | ERROR | ERROR |
| test_editor.Checks.test_detect | ERROR | 通过 | 通过 |
| test_editor.Checks.test_local_model_and_clip_boundaries | ERROR | ERROR | ERROR |
| test_editor.Checks.test_short_clip | ERROR | ERROR | 通过 |
| test_material_match.MaterialTest.test_extension_only_mp4 | ERROR | ERROR | 通过 |
| test_material_match.MaterialTest.test_real_import_index_and_duplicate | ERROR | ERROR | 通过 |
| test_picker_p1.PickerRegression.test_proof_is_read_only_and_versioned | ERROR | ERROR | ERROR |
| test_scene_detail.SceneDetailTests.test_extra_probe_needs_both_models_and_multiple_frames | ERROR | ERROR | ERROR |
| test_scene_reuse.SceneReuse.test_compound_actions_need_independent_evidence | ERROR | ERROR | ERROR |
| test_studio.Studio.test_all_transitions_and_effects | ERROR | 通过 | 通过 |
| test_studio.Studio.test_feed_crop_is_rendered_and_validated | ERROR | 通过 | 通过 |
| test_studio.Studio.test_feed_uses_table_as_evidence_not_footage | ERROR | 通过 | 通过 |
| test_studio.Studio.test_guanghe_captions_and_export | ERROR | 通过 | 通过 |
| test_studio.Studio.test_guanghe_default | ERROR | 通过 | 通过 |
| test_studio.Studio.test_image_permissions_and_reuse | ERROR | 通过 | 通过 |
| test_studio.Studio.test_poster_formats_and_cast | ERROR | 通过 | 通过 |
| test_studio.Studio.test_shelf | ERROR | ERROR | ERROR |
| test_studio.Studio.test_text_scene_and_failure | ERROR | 通过 | 通过 |

## 4. 四源试剪的五段耗时

C01–04 使用已有索引、OCR 及主图，隔离输出，未联网提交。业务总表计时 254.105 s，匹配结束后任务计时 248.827 s。下表按进度首次出现的时刻分摊，采样间隔约 0.2 s。三位小数用于核对加总，不代表逐函数精度。

| 阶段 | 秒 | 口径 |
|---|---:|---|
| 预处理 | 0.891 | 总时长减匹配与任务时间的余量，含哈希校验、模块加载和初始化 |
| 匹配 | 4.387 | 直接计时的固定池选材调用 |
| 候选生成 | 62.762 | 请求至第一次渲染 62.561，加第一次重选有记录的比对 0.201，含提交、分析、编排、历史读取 |
| 渲染 | 137.842 | 27.927 + 42.194 + 67.721，含镜头分析、剪辑、合并至首次 AI 抽检 |
| 质检与尾部处理 | 48.223 | 17.078 + 16.275 + 14.870，含抽检、授权和重复检查、未独立打点的重选开销与末次保存 |
| **总计** | **254.105** | 比约 240 s 参考值多约 14.105 s，非同机版本对照 |

| 候选 | 渲染起点 | 首次 AI 抽检 | 下一次可见比对、渲染或完成 |
|---|---:|---:|---:|
| 初选 | 62.561 | 90.488 | 107.566 |
| 重选 1 | 107.767 | 149.961 | 166.236 |
| 重选 2 | 166.236 | 233.957 | 248.827 |

所有边界以任务开始为零点，第二次重选没有独立比对开始时间。无法从原记录还原纯模型推理或纯质检净耗时。15 s 试片 8 镜全部超过 1.55 倍，最长一次候选渲染为 67.721 s，第 3 镜 3.667–6.533 s 达 2.55 倍。业务流只留 1 条预览，初检通过 0 条。技术组最大 3.00 倍，C18 保留 42.2%。44 个独立输出镜头共留 176 帧。单、四、十二源按顺序技术剪辑为 10.3731、15.6617、32.2037 s，不可替代选品耗时。三路并发进程树峰值 CPU 94%、RSS 1760.1 MiB，父进程句柄 319 增至 338，不能据短测排除泄漏。

## 5. 其他失败、跳过及警告

- 未做真实平台上传、完整正式客户端断点重启、长时间泄漏、全行业样本及同机旧版复跑。生产审核率未知。界面回放超时仍显示 TimeoutExpired，直接长路径为 WinError 3。第一次队列超时测试因清晰区间不足提前返回，另一次才注入超时，子进程由驱动结束。暂停后仍渲染 4.531 s。
- 试片还有开场提问缺少回答、卖点缺实拍或解说、未核同款与授权、缺完整初检记录及来源限制。测试中另有损坏文件 moov 缺失、时长或编码拒绝、空目录无有效视频、重复文件提示。离线代表帧缺文件，退出有 WinError 10054 和服务线程 12 s 内未退出，隔离进程随后结束。
- 警告包含 Starlette TestClient 的 httpx 弃用，故障测试的 Astra HTTP 408、限流或额度不足、超时，索引或 OCR 抽检失败、原声识别失败、成片文字复核失败、缺模型导致多帧分析回退、片段索引待重建、代表帧提取失败和商品标签补充失败。测试构造的外部服务错误不代表生产账号实际被限流。
- 锁池驱动首次缺文件后缀退出 2，补齐后才锁定样本。匹配差异检查退出 1。两次在线 pip 在 400 s 超时，导入缺 starlette。首次离线包缺兼容 Click 退出 1，补齐后干净服务与页面可用。npm ci 退出 0，提示可升级，二进制缺失检查退出 3，独立下载超时退出 124。已安装客户端模拟退出 47 后重试成功。暂存与工作树差异检查为 0，历史导入差异检查退出 2，仍有 36 个文件尾空行。
