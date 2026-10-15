项目、器件和节点分文件存在本地 JSON，可以整份导入导出.

Flask 入口是 app.py。project、devices、nodes 分开落盘，/api/project 读取时再拼起来。没有账号，也不接云端。data/project.json 是当前会话文件，不入库。