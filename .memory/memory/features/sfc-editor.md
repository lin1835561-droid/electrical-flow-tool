拖拽步骤和连线，填写执行器与检测，得到结构化流程 JSON.

节点类型有 step、merge、branch、end、decision。分支的每条出线同时开始；汇合要等全部入线完成。画布坐标 canvas 只负责方块位置，不参与 IO 或 BOM。主界面是 static/js/editor.js。