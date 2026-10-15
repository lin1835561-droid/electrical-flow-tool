ensureFlow() 会按固定键集重建 flow。漏掉的键会在下次刷新面板时丢掉.

每增加一个 flow 字段，都要放进 static/js/editor.js 的这个键集。时长、关联、方向、报警标识、汇合方式都是这样留下来的。