自定义执行器和检测类型放在工程外，全项目共用一份.

文件路径是 data/type_library.json，由 core/type_library.py 读写；仓库里可以还没有这份文件，缺了就当空库。内置下拉在 core/schema.py。阀、指示灯、急停已从新步骤的下拉里拿掉，旧数据保持原类型和原来的点数。