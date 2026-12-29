"""电气流程工具 —— Flask 入口。

端点：
    ping / 主页
    /api/project   GET=组装视图（project + devices + nodes + manual_additions）/ POST+PUT=保存项目元信息
    /api/nodes     节点 CRUD（见 core/node_api.py）
    /api/devices   器件库 CRUD（见 core/device_api.py）
    /api/import    工程文件整体导入（见 core/transfer_api.py）
    /api/parts     要料打底、硬校验、CSV 导出（见 core/parts_api.py）
    /api/agent     要料会话、上下文窗口、Agent 接入（见 core/agent_api.py）
    /api/flow      口述画图、体检（见 core/flow_api.py）
    /api/canvas    画布版本
    /api/backups   自动备份列表与恢复
"""

from flask import Flask, jsonify, render_template, request

import config
from core.data_store import assemble_project, merge_project_fields
from core.device_api import device_bp
from core.node_api import node_bp
from core.agent_api import agent_bp
from core.flow_api import flow_bp
from core.parts_api import parts_bp
from core.transfer_api import transfer_bp
from core.type_api import type_bp

app = Flask(__name__)
app.config["SECRET_KEY"] = config.SECRET_KEY
# 保持字典插入顺序，让 /api/project 的输出与 SCHEMA.md 的书写顺序一致
app.json.sort_keys = False

app.register_blueprint(node_bp)
app.register_blueprint(device_bp)
app.register_blueprint(transfer_bp)
app.register_blueprint(type_bp)
app.register_blueprint(parts_bp)
app.register_blueprint(agent_bp)
app.register_blueprint(flow_bp)


# TODO: 端点变多后按模块拆成 Blueprint（如 editor/api.py）


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/ping")
def ping():
    return jsonify({"status": "ok"})


@app.route("/api/project", methods=["GET"])
def get_project():
    """返回完整项目 JSON（组装视图）。

    project / manual_additions 来自 data/project.json，
    devices / nodes 分别来自 data/devices.json、data/nodes.json（读取时现场拼装）。
    """
    return jsonify(assemble_project())


@app.route("/api/project", methods=["POST", "PUT"])
def update_project():
    """保存项目元信息：请求体中的字段浅合并进 project 对象，返回更新后的组装视图。

    兼容两种请求体：
        {"project": {"name": "...", "equipment_name": "..."}}   ← 前端 saveProject() 用这种
        {"name": "...", "equipment_name": "..."}                ← 扁平写法
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400

    incoming = payload.get("project")
    if not isinstance(incoming, dict):
        incoming = {k: v for k, v in payload.items() if k != "project"}

    return jsonify(merge_project_fields(incoming)), 200


if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
