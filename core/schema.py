"""电气流程工具 —— 核心数据契约（JSON Schema 的 Python 表达）。

依据: docs/SCHEMA.md (v0.3 → v1.1) + Charter.md 第十节
本模块只声明「结构 + 默认值」，不做校验；V1 用纯标准库，不引入 pydantic。

顶层结构（SCHEMA.md §顶层结构）：
    schema_version / project / devices / nodes / manual_additions   ← 编辑器(程序)产出，本模块负责
    io_assignments / bom_summary                                    ← Agent 1 产出
    drawing_instructions / plc_code_frame / hmi_design              ← Agent 2/3/4 产出
后五项由下游 Agent 写入，骨架阶段不在此构造。

devices（器件库）为 phase3-update2-003 新增：把"同一个物理器件跨多步重复抄写"
改成一个器件登记一次、节点用 device_id 引用。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

SCHEMA_VERSION = "1.13"

# v1.10：分支的出线不是二选一，每一条都同时开始。
PARALLEL_ACTION = "parallel"
# v1.10：汇合要等全部入线都完成，再往下走。
JOIN_AND = "and"

# ---------------------------------------------------------------- 枚举取值（与 SCHEMA.md 同步，仅作参考常量）

# decision（v1.4）：条件判断框 —— 一条入线、两条出线（success/fail），配 flow.max_retry_count 做重试计数
NODE_TYPES = ("step", "merge", "branch", "end", "decision")

# 器件库分类（phase3-update2-003）：
#   field  = 现场器件，参与流程（气缸 / 传感器 / 温控表…），节点用 device_id 引用
#   system = 系统级设备（HMI / PLC / 机柜设备…），真实存在但不画进流程
# 注意：空开 / 接触器 / 变压器 / 转换开关 / 保险丝 / 继电器 / 端子 **不属于**这两类，
# 它们是 PHASE4-INTEGRATION.md §4.1 的 hidden_components，由 Agent 按训练数据自动补。
DEVICE_CATEGORIES = ("field", "system")

# 信号角色（固定枚举）。下游 Agent 靠它确定 IO 方向：
#   actuator_output / alarm_output        → DO（产生输出）
#   status_feedback / safety_input       → DI（消耗输入）
#   operator_action                      → 通讯（HMI 软触发，**不占物理 IO**）
#   alarm_notice                         → 提示（**不占物理 IO**，只作参考信息）
# 与 docs/SCHEMA.md §2 同步。
FUNCTION_ENUMS = ("actuator_output", "status_feedback", "safety_input", "operator_action", "alarm_output", "alarm_notice", "other")
FUNCTION_NAMES = {
    "actuator_output": "执行动作（DO）",
    "status_feedback": "状态反馈（DI）",
    "safety_input": "安全保护（DI）",
    # phase3-update2-005 T008：由「人工操作（DI）」改为「人工操作（通讯）」——
    # HMI 按钮走通讯，不占PLC DI 通道，标DI 会让 Phase 4 多算一个物理输入点。
    "operator_action": "人工操作（通讯）",
    "alarm_output": "报警指示（DO）",
    # v1.6：报警提示 —— 「这里有一条报警，但它不需要单独的物理输出点」。
    # 与 alarm_output 的区别只在 IO：alarm_output 要占一个 DO（接灯/蜂鸣器），
    # alarm_notice 不占点，纯粹是给下游 Agent 写程序的参考信息。
    # 标了本角色的节点会被登记进「报警内容」候选池，同内容的节点由 Agent 合并为同一条报警。
    "alarm_notice": "报警提示（无 DO）",
    "other": "其他",
}

# 以下枚举仅在编辑器下拉框中作候选，**不参与 API 校验**：
# executor.type / detection.type / detection.signal_type 都是开放字符串，
# 用户可随时新增类型（如「温控表」「门窗开关」），校验必须是白名单之外的宽松处理。
EXECUTOR_TYPES = (
    "cylinder", "servo", "electric_actuator", "conveyor", "valve",
    "indicator", "emergency_stop", "other",
)

# 伺服 / 电动推杆的勾选（v1.7）。写在 executors[].io_config，不进器件库。
# 空配置（没选 bus/pulse，勾选也全否）不落库，避免把旧节点洗出一堆 false。
# 布尔只认 JSON true；缺键 = 没勾。
IO_CONFIG_BOOLS = (
    "di_home",          # 原点 DI（伺服）
    "di_limit_pos",     # 正极限 DI（伺服）
    "di_limit_neg",     # 负极限 DI（伺服）
    "di_alarm",         # 伺服报警 DI（仅脉冲计入）
    "do_pulse",         # 脉冲 DO，高速（仅脉冲计入）
    "do_direction",     # 方向 DO（仅脉冲计入）
    "do_alarm_reset",   # 清报警 DO（仅脉冲计入）
    "hs_di_1",          # 电动推杆霍尔 1，高速 DI
    "hs_di_2",          # 电动推杆霍尔 2，高速 DI
    "do_extend",        # 电动推杆伸出 DO
    "do_retract",       # 电动推杆缩回 DO
)
ELECTRIC_ACTUATOR_TYPE = "electric_actuator"
CONTROL_MODES = ("单电控", "双电控")
DETECTION_SIGNAL_TYPES = ("DI常开", "DI常闭", "AI模拟量", "DI脉冲")
FAIL_ACTIONS = ("alarm_stop", "alarm_pause", "retry", "ignore", "rollback")

# v1.8：任何执行机构都能用 flow.related_action_id 连成同一台设备，不再按类型开白名单。
# 点数见 count_linked_executor_io。下面这份只决定「没勾就是 0」还是「一台 1 个输出」：
# 伺服 / 电动推杆走勾选加总；其余类型（含以后新加的普通执行机构）一台算 1 个 DO。
# v1.9：这份名单同时决定「同方向还要不要问同一位置」。在名单里 → 问；不在 → 同方向直接沿用检测。
CHECKLIST_IO_TYPES = ("servo", ELECTRIC_ACTUATOR_TYPE)

# 已关联步骤的动作方向（v1.9，v1.13 增加 stop）。缺省 None = 还没选（旧数据）。
# 只在 related_action_id 有值时必填。stop 只给伺服 / 电动推杆（CHECKLIST_IO_TYPES）。
# 气缸、阀等没有这一项。选了 stop 也不另占点。
ACTION_DIRECTIONS = ("same", "reverse", "stop")

# v1.12：伺服这一步怎么走完。只存在 executors[].motion，不进 flow，也不另占 DI/DO。
# v1.13：走位置靠伺服自己报到位；走速度只记速度，转起来就算这一步成功。
# confirm_detection / stop_detection 是旧文件留下的，读的时候保留，成功与否不要看它们。
MOTION_MODES = ("position", "velocity")
POSITION_REFS = ("absolute", "relative")

MANUAL_ADDITION_TYPES = ("indicator", "emergency_stop", "button", "speaker", "other")
PLC_FAMILIES = ("三菱", "西门子", "欧姆龙", "其他")

# 注：原先这里有一份 EXECUTOR_PARAM_FIELDS（按执行器类型预设参数键）——
# 全项目无人引用，且与「机械尺寸不记录」的设计相悖，T013 已删除。
# executor.parameters 一律作为**开放扩展容器**处理，后端不校验、不预设任何键。


# ---------------------------------------------------------------- 数据类

@dataclass
class Device:
    """器件库中的一个物理器件（phase3-update2-003）。

    一条记录 = 一个物理器件实例（或一组同型同用途的实例，用 quantity 计数）。
    节点通过 device_id 引用它 —— 同一个气缸出现在多步里，器件库里仍然只有一条。

    数量口径：**引用次数 ≠ 数量**。「取袋气缸」被下降/上升两步引用，quantity 仍是 1。
    """

    device_id: str = ""
    category: str = "field"  # field=现场器件 | system=系统级设备，取值见 DEVICE_CATEGORIES
    name: str = ""
    type: str = ""  # 开放字符串：cylinder / 磁性开关 / HMI / PLC / 温控表…
    model: str = ""
    quantity: int = 1
    parameters: dict[str, Any] = field(default_factory=dict)
    control_mode: str = ""
    signal_alias: str = ""  # 传感器类器件适用
    signal_type: str = ""   # 传感器类器件适用
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Executor:
    """执行机构（一个动作）。

    device_id 非空 = 引用器件库里的器件（字段是链接时的镜像快照，权威值在 devices[]）；
    为空 = 该器件只属于这个节点（内联器件）。
    """

    device_id: str = ""
    type: str = ""
    model: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    control_mode: str = ""  # 气缸等自由字符串；伺服旧数据里常见「脉冲控制」
    # 伺服控制方式 + 勾选 / 电动推杆勾选。空字典 = 未配置（读回来当没有）。
    io_config: dict[str, Any] = field(default_factory=dict)
    # v1.12：伺服运行方式。None = 还没填（旧文件）。不参与 IO 计数。
    # v1.13 起界面不再填确认开关和停止信号；旧值留在这个字典里，逻辑不读。
    motion: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Detection:
    """检测元件（一个反馈回路）。device_id 语义同 Executor。"""

    device_id: str = ""
    type: str = ""
    part_model: str = ""
    signal_alias: str = ""
    signal_type: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EntryDevice:
    """前置条件器件（phase3-update2-002）。

    描述「进入该节点之前必须满足的条件」所对应的器件，如温控表（温度到达）、
    气压表（气压到达）、光电开关（袋库检测有袋）。

    字段集与 Detection 完全一致，便于下游 Agent 复用同一套解析 / IO 推导逻辑；
    语义上**恒为输入侧**（DI / AI）—— 条件即「等信号到来」，不存在 DO。
    """

    type: str = ""
    part_model: str = ""
    signal_alias: str = ""
    signal_type: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Flow:
    """流程衔接：进入条件 + 成功/失败去向。"""

    # phase3-update2-005 T009：以下两个字段在 UI 上已下线（前置条件改由连线拓扑推导），
    # **故意保留在契约里**做防御性兼容：旧 JSON 里可能已有数据，读回来时原样保留、不丢不写。
    # 编辑器不再渲染它们，也不会新写入；Phase 4 解析时按「无此字段」处理即可。
    entry_condition: str = ""
    entry_devices: list[EntryDevice] = field(default_factory=list)
    on_success_next_step: Optional[int] = None
    on_fail_action: str = "alarm_stop"
    on_fail_next_step: Optional[int] = None
    timeout_ms: int = 5000
    # v1.11：本步要保持多久（毫秒）。None = 没有固定时长，仍按检测或条件完成。
    # 和 timeout_ms 不是一回事：超时是最多等多久就报警。不要从步骤名字里猜这个数。
    duration_ms: Optional[int] = None
    # 同一台物理设备的另一步。v1.8 起不限执行机构类型。
    # 例：Node 10 的 related_action_id = 5，表示和 Node 5 是同一台。
    # 连通的节点点数只算一次（见 count_linked_executor_io）。
    # 默认 None = 未关联（旧数据无此键，读回来仍是 None）。
    related_action_id: Optional[int] = None
    # v1.9：已关联步骤相对那一步的动作方向。藏起来不清这个值。
    # same = 同方向（再次执行）；reverse = 反方向（复位/返回）；
    # stop = 停止（v1.13，仅伺服 / 电动推杆）；None = 还没选。
    action_direction: Optional[str] = None
    # v1.9：仅伺服 / 电动推杆、且动作方向是 same 时有意义。
    # True = 同一位置，沿用对方检测；False = 换了位置，检测自己填；None = 还没问或不适用。
    # 方向改成 stop 时这一问藏起来，已填的 true/false 留着，不要改成 false。
    same_position: Optional[bool] = None
    # v1.4：decision 节点的重试计数器上限（None = 不限次 / 非 decision 节点不适用）。
    # Agent 读到此值 >0 时生成 PLC 计数器逻辑 + 超阈值报警（见 PHASE4-INTEGRATION.md §3.4）。
    max_retry_count: Optional[int] = None
    # 报警内容（v1.5 引入，字段名保持 alarm_tag 以兼容旧数据；v1.6 起语义扩展）。
    # **同一个报警在多个节点触发时，这几处填同一句话**。
    # 例：Node 9「取袋气缸下降到位检测出错」与 Node 21（同名副本）是同一个报警，
    #     两处都写「取袋气缸下降到位检测出错」，Agent 据此当成同一条报警，
    #     而不是按节点数各做一套（见 PHASE4-INTEGRATION.md §3.5）。
    # ⚠️ 语义边界：它**只是「同一条报警」的参考信息，不代表该节点一定要有 DO 输出点**。
    #     报警有时只是给下游 Agent 写程序时的参考信息；是否分配报警位 / 报警输出，
    #     由节点的实际信号角色（alarm_output vs alarm_notice）与器件库决定，本字段不作为依据。
    # 自由文本：中文句子或英文大写标识都合法（只做精确字符串等值比较）；
    # 编辑器里从「已用过的报警内容」下拉选取，避免手打错字把一条报警拆成两条。
    # "" = 未指定（Agent 按节点各自独立处理）。
    alarm_tag: str = ""
    # v1.10：只在汇合（type=merge）上有意义，固定 "and" = 全部入线都完成才继续。
    # 其它类型是 None。缺这个键的旧汇合，读进来时补成 "and"。
    join_mode: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Outcome:
    """节点出线（成功/失败分支），见 Charter.md 第十节。"""

    condition: str = ""
    target_node: Optional[int] = None
    action_type: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CanvasPos:
    """画布坐标（编辑器专用，**不属于电气契约**）。

    用途只有一个：让编辑器刷新 / 重新打开工程后，把节点还原到用户摆过的位置。

    ⚠️ **下游 Agent 必须忽略本字段**（SCHEMA.md §2 已声明）：它描述的是「这个方块
    画在画布哪个位置」，与电气语义、IO 统计、BOM 都无关。放进 JSON 是因为布局也要
    跟着工程文件走（导出 / 导入 / 换机器），不是因为 Agent 需要它。

    x / y 为 None = 该节点从未在画布上定位过（旧数据 / 刚建就关页面），
    前端遇到 None 时按网格自动排布。
    """

    x: Optional[int] = None
    y: Optional[int] = None


@dataclass
class Node:
    """SFC 节点 = 一个设备动作。"""

    node_id: int = 0
    name: str = ""
    type: str = "step"
    function: str = "other"  # 信号角色，取值见 FUNCTION_ENUMS
    # 一个节点可以有多个并行动作（如「吸真空 + 加热」同时发生）与多个反馈回路
    executors: list[Executor] = field(default_factory=list)
    detections: list[Detection] = field(default_factory=list)
    # ↓ 兼容镜像（deprecated，v2.0 删除）：= executors[0] / detections[0]，由 node_api 自动维护，
    #   前端不读不写。存在的唯一目的：让只认 v1.0 结构的旧解析器仍能读到 executor.type。
    executor: Executor = field(default_factory=Executor)
    detection: Detection = field(default_factory=Detection)
    flow: Flow = field(default_factory=Flow)
    outcomes: list[Outcome] = field(default_factory=list)
    notes: str = ""

    # 画布坐标（v1.4 新增）。刻意排在最后并单独注释：它不属于电气契约，
    # 只是让工程文件记住「节点摆哪儿」。Agent 读节点时忽略它。
    canvas: CanvasPos = field(default_factory=CanvasPos)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Project:
    """项目元信息。"""

    name: str = ""
    equipment_name: str = ""
    description: str = ""
    created_by: str = ""
    created_at: str = ""
    plc_model: str = ""  # 初始为空，Agent 1 选型后填入
    plc_family: str = ""  # 初始为空，Agent 1 选型后填入
    plc_io_reservation_di: int = 0  # Agent 1 填写
    plc_io_reservation_do: int = 0  # Agent 1 填写

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------- 空结构

def normalize_io_config(raw: Any) -> Optional[dict[str, Any]]:
    """把 io_config 收成稳定键集。

    没选控制方式、勾选也全否 → 返回 None（调用方不要写入该键）。
    已经选了 bus 或 pulse 时，即使一个点都没勾也保留：这和「旧的脉冲控制、还没勾」不是一回事。
    """
    if not isinstance(raw, dict):
        return None
    bus = raw.get("control_bus")
    bus = bus if bus in ("bus", "pulse") else ""
    flags = {key: raw.get(key) is True for key in IO_CONFIG_BOOLS}
    if bus == "" and not any(flags.values()):
        return None
    out: dict[str, Any] = {"control_bus": bus}
    out.update(flags)
    return out


def count_executor_io(executor: Any) -> dict[str, int]:
    """按勾选加总一个执行器的 DI/DO。

    返回 di / do / hs_di / hs_do。hs_* 已经算进 di / do，只是单独标出高速点。

    伺服、电动推杆用本函数的结果**替换**「每个 executor 算 1 个 DO」，不要再加一遍。
    其它类型返回全 0，调用方继续用原来的按元素计数。

    旧伺服（没有 io_config.control_bus）：
      control_mode 含「脉冲」且没勾点 → 1 个高速 DO（取袋机「伺服输送」保持这个数）
      其它没勾的伺服 → 1 个普通 DO（v1.6 的「每个动作 1 DO」）
    一旦 control_bus 写成 bus 或 pulse，只按勾选加总，不再另加这 1 点。
    """
    ex = executor if isinstance(executor, dict) else {}
    type_ = ex.get("type") if isinstance(ex.get("type"), str) else ""
    raw_cfg = ex.get("io_config") if isinstance(ex.get("io_config"), dict) else {}
    explicit = raw_cfg.get("control_bus") if raw_cfg.get("control_bus") in ("bus", "pulse") else ""

    def flag(key: str) -> bool:
        return raw_cfg.get(key) is True

    if type_ == ELECTRIC_ACTUATOR_TYPE:
        hs = int(flag("hs_di_1")) + int(flag("hs_di_2"))
        do = int(flag("do_extend")) + int(flag("do_retract"))
        return {"di": hs, "do": do, "hs_di": hs, "hs_do": 0}

    if type_ != "servo":
        return {"di": 0, "do": 0, "hs_di": 0, "hs_do": 0}

    if explicit == "bus":
        di = int(flag("di_home")) + int(flag("di_limit_pos")) + int(flag("di_limit_neg"))
        return {"di": di, "do": 0, "hs_di": 0, "hs_do": 0}

    def pulse_checked() -> dict[str, int]:
        di = (
            int(flag("di_home")) + int(flag("di_limit_pos"))
            + int(flag("di_limit_neg")) + int(flag("di_alarm"))
        )
        hs_do = int(flag("do_pulse"))
        do = hs_do + int(flag("do_direction")) + int(flag("do_alarm_reset"))
        return {"di": di, "do": do, "hs_di": 0, "hs_do": hs_do}

    if explicit == "pulse":
        return pulse_checked()

    mode = ex.get("control_mode") if isinstance(ex.get("control_mode"), str) else ""
    pulse_keys = (
        "di_home", "di_limit_pos", "di_limit_neg", "di_alarm",
        "do_pulse", "do_direction", "do_alarm_reset",
    )
    if any(flag(key) for key in pulse_keys):
        return pulse_checked()
    if "脉冲" in mode:
        return {"di": 0, "do": 1, "hs_di": 0, "hs_do": 1}
    return {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0}


def _clean_free_number(value: Any) -> Optional[int | float]:
    """不限制正负和大小。空、布尔、非数字丢掉。整数保持整数。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        if value.is_integer():
            return int(value)
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            num = float(text)
        except ValueError:
            return None
        if num != num or num in (float("inf"), float("-inf")):
            return None
        if num.is_integer():
            return int(num)
        return num
    return None


def _clean_detection_ref(raw: Any) -> Optional[dict[str, Any]]:
    """指向本步 detections[] 的一条。序号和别名都留下，方便人改顺序后还能对上。"""
    if not isinstance(raw, dict):
        return None
    index = raw.get("index")
    if isinstance(index, bool):
        index_out: Optional[int] = None
    elif isinstance(index, int) and index >= 0:
        index_out = index
    elif isinstance(index, float) and index >= 0 and index.is_integer():
        index_out = int(index)
    else:
        index_out = None
    alias = raw.get("signal_alias")
    alias_out = alias.strip() if isinstance(alias, str) else ""
    if index_out is None and not alias_out:
        return None
    return {"index": index_out, "signal_alias": alias_out}


def normalize_motion(raw: Any) -> Optional[dict[str, Any]]:
    """伺服运行方式。什么都没填 → None，调用方不要写入该键。

    旧文件没有 motion。不要补一个假的目标位置或速度。
    已经填过的数，界面收起时也原样保留。
    confirm_detection / stop_detection 同样保留。v1.13 起不拿它们判断成功，也不要因此删掉。
    """
    if not isinstance(raw, dict):
        return None
    mode = raw.get("mode") if raw.get("mode") in MOTION_MODES else ""
    target = _clean_free_number(raw.get("target"))
    speed = _clean_free_number(raw.get("speed"))
    if "unit" in raw and isinstance(raw.get("unit"), str):
        unit = raw["unit"].strip()
    elif mode == "position" or target is not None:
        unit = "mm"
    else:
        unit = ""
    position_ref = raw.get("position_ref") if raw.get("position_ref") in POSITION_REFS else None
    confirm = _clean_detection_ref(raw.get("confirm_detection"))
    stop = _clean_detection_ref(raw.get("stop_detection"))
    if (
        not mode and target is None and speed is None and position_ref is None
        and confirm is None and stop is None and unit in ("", "mm")
    ):
        return None
    return {
        "mode": mode,
        "target": target,
        "unit": unit,
        "position_ref": position_ref,
        "speed": speed,
        "confirm_detection": confirm,
        "stop_detection": stop,
    }


def resolve_detection_ref(detections: Any, ref: Any) -> Optional[int]:
    """在本步 detections[] 里找到被点名的那一条。找不到返回 None。

    别名在本步里只有一条对得上 → 用它（人调整了顺序也还能找到）。
    别名有多条 → 仍落在原序号上的那条优先，否则用第一条。
    别名已经没了 → 退回原序号，只要那个位置还有检测。
    两个都对不上 → None。不要另造一条检测，也不要因此多计一个 DI。
    """
    cleaned = _clean_detection_ref(ref)
    if cleaned is None or not isinstance(detections, list):
        return None
    alias = cleaned["signal_alias"]
    index = cleaned["index"]
    if alias:
        matches: list[int] = []
        for i, item in enumerate(detections):
            if not isinstance(item, dict):
                continue
            name = item.get("signal_alias")
            if isinstance(name, str) and name.strip() == alias:
                matches.append(i)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            if index in matches:
                return index
            return matches[0]
    if isinstance(index, int) and 0 <= index < len(detections) and isinstance(detections[index], dict):
        return index
    return None


def clean_duration_ms(value: Any) -> Optional[int]:
    """本步时长（毫秒）。空、0、负数、非数字都当成没有固定时长。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    ms = int(round(float(value)))
    if ms <= 0:
        return None
    return ms


def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _typed_executors(node: dict[str, Any]) -> list[dict[str, Any]]:
    raw = node.get("executors")
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if isinstance(item, dict) and isinstance(item.get("type"), str) and item["type"]:
            out.append(item)
    return out


def _merge_checklist_executor(executors: list[dict[str, Any]]) -> dict[str, Any]:
    """同一台设备上各步勾选取并集。脉冲优先于总线；都没写控制方式时留给旧口径。"""
    flags = {key: False for key in IO_CONFIG_BOOLS}
    buses: list[str] = []
    control_mode = ""
    type_ = executors[0].get("type") if isinstance(executors[0].get("type"), str) else ""
    for ex in executors:
        cfg = ex.get("io_config") if isinstance(ex.get("io_config"), dict) else {}
        bus = cfg.get("control_bus")
        if bus in ("bus", "pulse"):
            buses.append(bus)
        for key in IO_CONFIG_BOOLS:
            if cfg.get(key) is True:
                flags[key] = True
        mode = ex.get("control_mode") if isinstance(ex.get("control_mode"), str) else ""
        if "脉冲" in mode:
            control_mode = mode
        elif not control_mode and mode:
            control_mode = mode
    merged: dict[str, Any] = {"type": type_, "control_mode": control_mode}
    bus = "pulse" if "pulse" in buses else ("bus" if "bus" in buses else "")
    if bus or any(flags.values()):
        io: dict[str, Any] = {"control_bus": bus}
        io.update(flags)
        merged["io_config"] = io
    return merged


def _detection_di(node: dict[str, Any]) -> int:
    raw = node.get("detections")
    if not isinstance(raw, list):
        return 0
    count = 0
    for item in raw:
        if not isinstance(item, dict):
            continue
        signal = item.get("signal_type") if isinstance(item.get("signal_type"), str) else ""
        alias = item.get("signal_alias") if isinstance(item.get("signal_alias"), str) else ""
        kind = item.get("type") if isinstance(item.get("type"), str) else ""
        if not signal and not alias and not kind:
            continue
        if "模拟" in signal:
            continue
        count += 1
    return count


def _plain_output(type_: str, nodes: list[dict[str, Any]]) -> bool:
    if type_ in CHECKLIST_IO_TYPES:
        return False
    return any(node.get("function") in ("actuator_output", "alarm_output") for node in nodes)


def inherits_linked_detection(node: Any) -> bool:
    """这一步的检测是不是沿用被关联步骤的，因而不另计 DI。

    只藏不删：调用方跳过计数即可，不要清掉本步的 detections[]。
    没写 action_direction 的旧数据返回 False，检测仍按每条各计（v1.8 口径）。
    action_direction 为 stop 时也返回 True：停止步不另计检测，不管 same_position。
    """
    if not isinstance(node, dict):
        return False
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    if _as_int(flow.get("related_action_id")) is None:
        return False
    if flow.get("action_direction") == "stop":
        return True
    if flow.get("action_direction") != "same":
        return False
    types = []
    for executor in _typed_executors(node):
        type_ = executor.get("type") if isinstance(executor.get("type"), str) else ""
        if type_:
            types.append(type_)
    if any(type_ in CHECKLIST_IO_TYPES for type_ in types):
        return flow.get("same_position") is True
    return True


def count_linked_executor_io(nodes: Any) -> dict[str, int]:
    """按 related_action_id 的连通分量计一台设备的点。

    连在一起的节点是同一台物理设备，不是两两配对。
    勾选类（伺服、电动推杆）把组内各步勾过的点取并集，每个点只计一次。
    其它执行机构每台 1 个 DO。

    检测元件：反方向各计各的。同方向且沿用对方检测时，本步的 detections[] 不另计 DI
    （数据还在节点上）。停止（stop）这一步的检测也不另计。没填动作方向的旧数据仍按每条反馈各计。
    停止步上的勾选仍并进这一台，不会因为多了一步就再加一套点。

    单个节点上挂了多个执行机构、又没和别的节点关联时，仍按每个动作各算一台。
    """
    total = {"devices": 0, "di": 0, "do": 0, "hs_di": 0, "hs_do": 0, "cylinder_valve_do": 0}
    if not isinstance(nodes, list):
        return total

    by_id: dict[int, dict[str, Any]] = {}
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_id = _as_int(node.get("node_id"))
        if node_id is None:
            continue
        by_id[node_id] = node
        if not inherits_linked_detection(node):
            total["di"] += _detection_di(node)

    parent: dict[int, int] = {node_id: node_id for node_id in by_id}

    def find(node_id: int) -> int:
        while parent[node_id] != node_id:
            parent[node_id] = parent[parent[node_id]]
            node_id = parent[node_id]
        return node_id

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for node_id, node in by_id.items():
        flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
        related = _as_int(flow.get("related_action_id"))
        if related is not None and related in by_id and related != node_id:
            union(node_id, related)

    groups: dict[int, list[int]] = {}
    for node_id in by_id:
        groups.setdefault(find(node_id), []).append(node_id)

    def add_checklist(executor: dict[str, Any]) -> None:
        counted = count_executor_io(executor)
        total["di"] += counted["di"]
        total["do"] += counted["do"]
        total["hs_di"] += counted["hs_di"]
        total["hs_do"] += counted["hs_do"]

    def add_plain(type_: str) -> None:
        total["do"] += 1
        if type_ in ("cylinder", "valve"):
            total["cylinder_valve_do"] += 1

    for member_ids in groups.values():
        members = [by_id[node_id] for node_id in member_ids]
        typed: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for member in members:
            for executor in _typed_executors(member):
                typed.append((member, executor))
        if not typed:
            continue
        if len(members) == 1:
            for member, executor in typed:
                total["devices"] += 1
                type_ = executor.get("type") if isinstance(executor.get("type"), str) else ""
                if type_ in CHECKLIST_IO_TYPES:
                    add_checklist(executor)
                elif _plain_output(type_, [member]):
                    add_plain(type_)
            continue
        by_type: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
        for member, executor in typed:
            type_ = executor.get("type") if isinstance(executor.get("type"), str) else ""
            by_type.setdefault(type_, []).append((member, executor))
        for type_, pairs in by_type.items():
            total["devices"] += 1
            owners = [member for member, _executor in pairs]
            executors = [executor for _member, executor in pairs]
            if type_ in CHECKLIST_IO_TYPES:
                add_checklist(_merge_checklist_executor(executors))
            elif _plain_output(type_, owners):
                add_plain(type_)

    return total


def upgrade_loaded_node(node: dict[str, Any]) -> dict[str, Any]:
    """把旧节点补成当前契约。已填写的值保留，缺的键补默认值。

    分支：每条出线都是同时开始，写在 outcomes[]（action_type=parallel）。
    on_success_next_step / on_fail_next_step 收成空，避免下游把其中一条当成唯一下一步。
    原来的目标都留在 outcomes 里，不丢。
    汇合：flow.join_mode 写成 "and"（等全部入线完成再继续）。
    本步时长：缺 duration_ms 时补 null，不从步骤名字里猜。已填写的毫秒数保留。
    """
    node_type = node.get("type") if isinstance(node.get("type"), str) else "step"
    raw_flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    flow = Flow().to_dict()
    flow.update(raw_flow)

    raw_outcomes = node.get("outcomes") if isinstance(node.get("outcomes"), list) else []
    outcomes = [dict(item) for item in raw_outcomes if isinstance(item, dict)]

    if node_type == "merge":
        flow["join_mode"] = JOIN_AND
    else:
        flow["join_mode"] = None
    flow["duration_ms"] = clean_duration_ms(flow.get("duration_ms"))

    if node_type == "branch":
        seen: list[int] = []
        parallel: list[dict[str, Any]] = []

        def add(target: Any, condition: Any) -> None:
            target_id = _as_int(target)
            if target_id is None or target_id in seen:
                return
            seen.append(target_id)
            parallel.append({
                "condition": condition if isinstance(condition, str) else "",
                "target_node": target_id,
                "action_type": PARALLEL_ACTION,
            })

        for item in outcomes:
            add(item.get("target_node"), item.get("condition"))
        add(flow.get("on_success_next_step"), "")
        add(flow.get("on_fail_next_step"), "")
        outcomes = parallel
        flow["on_success_next_step"] = None
        flow["on_fail_next_step"] = None

    node["flow"] = flow
    node["outcomes"] = outcomes
    return node


def empty_project() -> dict[str, Any]:
    """编辑器尚未录入时的初始空项目 JSON（/api/project 的返回体）。

    project 落为 {} 而非空 Project 字段集：此时还没有任何项目元数据，
    空字典更贴近「未录入」的语义（与 docs/SCHEMA.md 的示例一致）。
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "project": {},
        "devices": [],
        "nodes": [],
        "manual_additions": [],
    }
