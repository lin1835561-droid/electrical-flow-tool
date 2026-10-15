卡片藏起来或列表被 innerHTML 清空之后，不要从空 DOM 同步回模型.

flushLiveCards 先把还亮着的卡片收进内存，藏了之后 syncItemsFromCards 不从空 DOM 读。器件面板重建时用 deviceRendering 挡住失焦把旧值写回去。