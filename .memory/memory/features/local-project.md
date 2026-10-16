项目、器件和节点分文件存在本地 JSON，可以整份导入导出。

Flask 入口是 app.py。project、devices、nodes 分开落盘，/api/project 读取时再拼起来。没有账号，也不接云端。data/project.json 是当前会话文件，不入库。

顶栏「新建」要先确认，确认后用空工程走 POST /api/import，服务器先快照再清空画布；取消则不动。顶栏「保存」在「打开…」留下 File System Access 句柄时写回同一文件，没有句柄时走「另存为…」。新建成功后丢掉句柄，避免把空白工程写回旧文件。