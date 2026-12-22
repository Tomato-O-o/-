# 剪序 P1 本机试点

在开发源码根目录使用本机 Python 3.12 和项目内 .runtime、.vision、.scene、.inference。安装版和原剪序服务无需启动。P1 只写项目根下 P1-本机试点。单机、单店、受信本机用户模型，勿开放端口给其他设备或部署到共享服务器。

## 入口

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -B -X utf8 -m p1.freeze
& $py -B -X utf8 -m p1.inventory
& $py -B -X utf8 -m p1.report
& $py -B -X utf8 -m p1.audit
& $py -B -X utf8 -m p1.review
& $py -B -X utf8 -m p1.topics
& $py -B -X utf8 -m p1.launch
```

freeze 首次保存数据库一致性备份、清单、授权记录和旧成片附属记录，媒体仅记摘要，重跑只验快照。inventory 对当前目录整批盘点，按 SHA-256 复用技术解码缓存。report 输出 CSV 和首次开发排除池。audit 对现有商品逐画幅只读查询。review 仅复验两个试验品类，按事件和版本缓存，不改 P0。topics 保留待补线索版本。并非持续监听。历史和主题页展示最近一次扫描快照。

## 数据和权限

schema.sql 定义隔离表。media 按完整摘要去重，film 保留路径、内容与流程快照的版本键，current_file 原子切换，shot 按原片毫秒半开区间追溯。scan 保留每次结果。topic 保留线索，job 仅预留，尚无执行器。

rights 仅接受可信后端的权利记录，按店铺、原片、用途取最新修订，时间用 Unix 秒，包含起点、不含到期时点。evidence 按文件版本、店铺、商品取最新核验，关联商品资料摘要、镜头修订摘要、授权修订与逐项结论。缺少凭据时拒绝。当前没有真实凭据生产者。隔离测试数据不可写入业务库。usage 以店铺和请求号做幂等，记录服务端交付原文件的请求，不保证接收端保存完成。旧平台状态只读。

GET /p1/catalog、/p1/films、/p1/topics、/p1/jobs、/p1/matches 只读。POST /p1/take 按商品、版本、动作重新核验并返回原始字节。仅限 127.0.0.1:18737，同源会话与写请求头检查。不给客户端提供路径、权利写入、渲染或发布接口。服务日志在试点目录。停止时核对本机端口、PID 和命令行 -m p1.server，避免停止其他 Python 服务。

## 回归

```powershell
ruff check p1
ruff format --check p1
node --check p1/app.js
& $py -B -X utf8 -m p1.test_pilot -v
& $py -B -X utf8 -m p1.browser_check
```

test_pilot 使用临时合成图和临时数据库。browser_check 要求本机试点已启动，检查当前历史盘点、选品切换和窄屏布局，写入此次浏览器测量和截图。测量不能代替双人盲评。
