按类型和关联计 DI/DO，关联步跟着链尾，不把旧类型另算一台.

执行器可填 device_name，关联步只读链尾那一份。气缸端名称由用户定，同一台同一端的检测只计一次。单电控或没写控制方式是 1 个 DO，双电控是 2 个 DO。伺服和电动推杆按勾选并集，停止步不另占点。权威实现是 core/schema.py 的 count_linked_executor_io，浏览器侧 static/js/executor-io.js 用同一套规则。正式 IO 表导出还没有单独页面。