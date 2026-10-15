编辑器后端用 Flask，前端用原生 HTML/CSS/JS，不引入 React 或 Vue.

主 UI 在 static/js/editor.js，点数在 static/js/executor-io.js 和 core/schema.py，自定义类型在 core/type_library.py 与 data/type_library.json。docs/TECH_STACK.md 把 PyInstaller、ezdxf、Ollama 写成目标，当前 requirements.txt 只有 Flask，这些还没进仓库。