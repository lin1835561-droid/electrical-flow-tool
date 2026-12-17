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

SCHEMA_VERSION = "1.18"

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
# 下拉里还提供的类型。阀 / 指示灯 / 急停不再出现在下拉里，但旧数据的 type 字符串保持原样。
EXECUTOR_TYPES = (
    "cylinder", "servo", "electric_actuator", "vacuum", "vfd", "motor",
    "heater", "stepper", "vibrator", "conveyor",
    "valve", "indicator", "emergency_stop", "other",
)
LEGACY_EXECUTOR_TYPES = ("valve", "indicator", "emergency_stop")
# 下拉当前候选（不含旧类型）。界面用这份，计数不拿它当白名单。
EXECUTOR_TYPE_CHOICES = (
    "cylinder", "servo", "electric_actuator", "vacuum", "vfd", "motor",
    "heater", "stepper", "vibrator", "conveyor",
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
# 电动推杆控制方式（v1.15）。空字符串 = 旧数据，仍按霍尔 + 伸出/缩回计。
ACTUATOR_MODES = ("comm", "pulse", "discrete")  # 通讯 / 脉冲 / 开关量
VFD_SPEED_MODES = ("multi", "analog", "comm")  # 多段速端子 / 模拟量 / 通讯
MOTOR_DIRECTIONS = ("single", "reversible")  # 单向 / 正反转
HEATER_CONTROLS = ("meter", "plc")  # 温控表 / PLC
CYLINDER_ENDS = ("extend", "retract")
CYLINDER_END_DEFAULT = {"extend": "伸出", "retract": "缩回"}
CYLINDER_END_SUFFIX = {"extend": "伸出到位", "retract": "缩回到位"}
# 手填别名常见叫法。用户把端名称改成其中某个字之后，以填写的名称为准。
CYLINDER_END_ALIASES = {
    "extend": ("伸出", "下降", "前进", "推出"),
    "retract": ("缩回", "上升", "后退", "收回"),
}
CYLINDER_END_STRIP = (
    "伸出", "缩回", "上升", "下降", "前进", "后退", "推出", "收回",
    "打开", "关闭", "夹紧", "松开",
)
# 写在 executors[].spec。空的不落库。跟当前类型无关的键留着，界面藏起来不删。
SPEC_TEXT_KEYS = (
    "controller_model", "actuator_mode", "power", "voltage",
    "speed_mode", "direction_mode", "temp_control", "type_name",
    "end_a_name", "end_b_name",
)
SPEC_BOOL_KEYS = (
    "vacuum_detect", "vacuum_break", "break_only", "reversible", "fault_signal",
    "thermal_relay", "home", "speed_adjust", "temp_reached", "has_brake",
)
SPEC_COUNT_KEYS = ("custom_di", "custom_do")
SPEC_TEXT_CHOICES = {
    "actuator_mode": ACTUATOR_MODES,
    "speed_mode": VFD_SPEED_MODES,
    "direction_mode": MOTOR_DIRECTIONS,
    "temp_control": HEATER_CONTROLS,
}
# 这些类型的点数不走「一台 1 个 DO」，走 count_executor_io。
# 伺服 / 电动推杆仍不看信号角色（和 v1.7 一样）。其余要节点是执行动作或报警指示才计。
GATED_FORMULA_TYPES = ("vacuum", "vfd", "motor", "heater", "stepper", "vibrator")
DETECTION_SIGNAL_TYPES = ("DI常开", "DI常闭", "AI模拟量", "DI脉冲")

# 检测类型（v1.14）。下拉候选，不参与白名单校验。
# 压力覆盖压力开关和气压表/真空表；温度覆盖温度传感器和温控表。
# 输出管型默认 NPN，不在每条检测上再存 NPN/PNP。
DETECTION_TYPES = (
    "磁性开关", "光电传感器", "接近开关", "压力", "温度",
    "称重", "料位", "编码器", "其他",
)
PHOTO_METHODS = ("对射", "漫反射", "反射板", "背景抑制", "其他")
PRESSURE_SIGNS = ("正压", "负压")
PRESSURE_FORMS = ("开关", "带显示的表")
TEMP_SENSOR_KINDS = ("K", "J", "T", "E", "S", "PT100", "PT1000", "其他")
LEVEL_METHODS = ("阻旋", "电容", "音叉", "其他")
WEIGH_READOUTS = ("仪表", "模块")
# 全部可选，空字符串 = 没填。与类型无关的键仍写出空串，避免刷新时丢键。
DETECTION_DETAIL_KEYS = (
    "measured_object",   # 被测物，每种类型都有
    "photo_method",      # 光电：对射 / 漫反射 / 反射板 / 背景抑制 / 其他
    "detect_distance",   # 光电、接近开关
    "sensor_size",       # 接近开关尺寸，如 M8 / M12 / M18
    "pressure_sign",     # 正压 / 负压
    "pressure_form",     # 开关 / 带显示的表
    "range_text",        # 压力、称重的量程
    "temp_sensor_kind",  # 热电偶 / 热电阻种类
    "sensor_count",      # 称重传感器数量
    "weigh_readout",     # 仪表 / 模块
    "level_method",      # 料位：阻旋 / 电容 / 音叉 / 其他
    "pulses_per_rev",    # 编码器每圈脉冲数
)
DETECTION_FIELDS_BY_TYPE = {
    "光电传感器": ("measured_object", "photo_method", "detect_distance"),
    "接近开关": ("measured_object", "detect_distance", "sensor_size"),
    "磁性开关": ("measured_object",),
    "压力": ("measured_object", "pressure_sign", "pressure_form", "range_text"),
    "温度": ("measured_object", "temp_sensor_kind"),
    "称重": ("measured_object", "range_text", "sensor_count", "weigh_readout"),
    "料位": ("measured_object", "level_method"),
    "编码器": ("measured_object", "pulses_per_rev"),
}
# 旧类型 → (新类型, 仅在目标键为空时补上的默认值)。不要覆盖已经填过的值。
DETECTION_TYPE_MIGRATION = {
    "压力开关": ("压力", {"pressure_form": "开关"}),
    "气压表": ("压力", {"pressure_form": "带显示的表", "pressure_sign": "正压"}),
    "真空表": ("压力", {"pressure_form": "带显示的表", "pressure_sign": "负压"}),
    "压力表": ("压力", {"pressure_form": "带显示的表"}),
    "温度传感器": ("温度", {}),
    "温控表": ("温度", {}),
}
# 这三种以前混在执行器下拉里。读入时改挂到 detections[]，执行器里删掉。
SENSOR_EXECUTOR_TYPES = ("温控表", "气压表", "光电传感器")

FAIL_ACTIONS = ("alarm_stop", "alarm_pause", "retry", "ignore", "rollback")

# v1.8：任何执行机构都能用 flow.related_action_id 连成同一台设备，不再按类型开白名单。
# 点数见 count_linked_executor_io。下面这份只决定「没勾就是 0」还是「一台 1 个输出」：
# 伺服 / 电动推杆走勾选加总；其余类型（含以后新加的普通执行机构）一台算 1 个 DO。
# v1.9：这份名单同时决定「同方向还要不要问同一位置」。在名单里 → 问；不在 → 同方向直接沿用检测。
CHECKLIST_IO_TYPES = ("servo", ELECTRIC_ACTUATOR_TYPE)

# 已关联步骤的动作方向（v1.9，v1.13 增加 stop，v1.14 增加 home 回原点）。缺省 None = 还没选（旧数据）。
# 只在 related_action_id 有值时必填。stop / home 只给伺服 / 电动推杆（CHECKLIST_IO_TYPES）。
# 气缸、阀等没有这一项。选了 stop / home 也不另占点 —— 回原点在程序里是找原点的连续正反动作，
# 由伺服/程序自己完成，原点开关与「回原完成」另由检测步表达。
ACTION_DIRECTIONS = ("same", "reverse", "stop", "home")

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
    # v1.17：这一台设备叫什么（取袋气缸 / 移袋气缸 / 取袋吸盘）。空 = 没填。
    # 不要从步骤名猜。关联步只读根步骤上的这一个，不另存一份。
    device_name: str = ""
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
    """检测元件（一个反馈回路）。device_id 语义同 Executor。

    v1.14 起按类型多一组可选字段（见 DETECTION_DETAIL_KEYS）。空字符串表示没填。
    开关量输出默认 NPN，不在这里存 NPN/PNP。
    """

    device_id: str = ""
    type: str = ""
    part_model: str = ""
    signal_alias: str = ""
    signal_type: str = ""
    measured_object: str = ""
    photo_method: str = ""
    detect_distance: str = ""
    sensor_size: str = ""
    pressure_sign: str = ""
    pressure_form: str = ""
    range_text: str = ""
    temp_sensor_kind: str = ""
    sensor_count: str = ""
    weigh_readout: str = ""
    level_method: str = ""
    pulses_per_rev: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EntryDevice:
    """前置条件器件（phase3-update2-002）。

    描述「进入该节点之前必须满足的条件」所对应的器件，如温控表（温度到达）、
    气压表（气压到达）、光电开关（袋库检测有袋）。

    字段集与 Detection 一致（不含 device_id），便于下游 Agent 复用同一套解析。
    语义上**恒为输入侧**（DI / AI）—— 条件即「等信号到来」，不存在 DO。
    v1.14 的类型与按类型字段同样落在这里。界面已不再编辑本列表，读入时原样保留并做类型迁移。
    """

    type: str = ""
    part_model: str = ""
    signal_alias: str = ""
    signal_type: str = ""
    measured_object: str = ""
    photo_method: str = ""
    detect_distance: str = ""
    sensor_size: str = ""
    pressure_sign: str = ""
    pressure_form: str = ""
    range_text: str = ""
    temp_sensor_kind: str = ""
    sensor_count: str = ""
    weigh_readout: str = ""
    level_method: str = ""
    pulses_per_rev: str = ""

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


def _zero_io() -> dict[str, int]:
    return {"di": 0, "do": 0, "hs_di": 0, "hs_do": 0}


def _spec_dict(executor: Any) -> dict[str, Any]:
    ex = executor if isinstance(executor, dict) else {}
    spec = ex.get("spec")
    return spec if isinstance(spec, dict) else {}


def clean_field_bag(raw: Any) -> Optional[dict[str, Any]]:
    """自定义类型的字段值。空的不写。只留字符串、数字、布尔。"""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            continue
        name = key.strip()
        if isinstance(value, str):
            out[name] = value
        elif isinstance(value, bool):
            out[name] = value
        elif isinstance(value, int):
            out[name] = value
        elif isinstance(value, float) and value == value and value not in (float("inf"), float("-inf")):
            out[name] = int(value) if value.is_integer() else value
    return out or None


def clean_executor_spec(raw: Any) -> Optional[dict[str, Any]]:
    """执行器按类型的可选字段。什么都没填 → None，调用方不要写入 spec。"""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    for key in SPEC_TEXT_KEYS:
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        text = value.strip()
        choices = SPEC_TEXT_CHOICES.get(key)
        if choices is not None and text not in choices:
            continue
        out[key] = text
    for key in SPEC_BOOL_KEYS:
        if raw.get(key) is True:
            out[key] = True
    mode = raw.get("vacuum_break_mode")
    if mode == "break_only":
        out["break_only"] = True
        out["vacuum_break"] = True
    elif mode == "builtin":
        out["vacuum_break"] = True
        out.pop("break_only", None)
    for key in SPEC_COUNT_KEYS:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if isinstance(value, float) and (value != value or not value.is_integer()):
            continue
        number = int(value)
        if number >= 0:
            out[key] = number
    return out or None


def _spec_flag(executor: Any, key: str) -> bool:
    return _spec_dict(executor).get(key) is True


def _spec_text(executor: Any, key: str) -> str:
    value = _spec_dict(executor).get(key)
    return value if isinstance(value, str) else ""


def is_custom_type(type_: str) -> bool:
    return isinstance(type_, str) and type_.startswith("custom:")


def is_gated_formula_type(type_: str) -> bool:
    return type_ in GATED_FORMULA_TYPES or is_custom_type(type_)


def _formula_io(executor: dict[str, Any], type_: str) -> Optional[dict[str, int]]:
    """v1.15 新类型的点数。不是这些类型就返回 None，交给伺服 / 旧口径。"""
    if type_ == "vacuum":
        # break_only：这一台只是破真空/通大气阀，1 个 DO。
        # 没写时仍是吸盘：吸合 1，vacuum_break 再 +1（吸盘自带破真空 = 2）。
        if _spec_flag(executor, "break_only"):
            do = 1
        else:
            do = 1 + int(_spec_flag(executor, "vacuum_break"))
        return {
            "di": int(_spec_flag(executor, "vacuum_detect")),
            "do": do,
            "hs_di": 0,
            "hs_do": 0,
        }
    if type_ == "vfd":
        speed = _spec_text(executor, "speed_mode")
        fault = int(_spec_flag(executor, "fault_signal"))
        if speed == "comm":
            do = 0
        else:
            do = 2 if _spec_flag(executor, "reversible") else 1
            # 三段速用两个速度端子，不是一个。
            if speed == "multi":
                do += 2
        return {"di": fault, "do": do, "hs_di": 0, "hs_do": 0}
    if type_ == "motor":
        do = 2 if _spec_text(executor, "direction_mode") == "reversible" else 1
        return {
            "di": int(_spec_flag(executor, "thermal_relay")),
            "do": do,
            "hs_di": 0,
            "hs_do": 0,
        }
    if type_ == "heater":
        do = 0 if _spec_text(executor, "temp_control") == "meter" else 1
        return {
            "di": int(_spec_flag(executor, "temp_reached")),
            "do": do,
            "hs_di": 0,
            "hs_do": 0,
        }
    if type_ == "stepper":
        return {
            "di": int(_spec_flag(executor, "home")),
            "do": 2,
            "hs_di": 0,
            "hs_do": 1,
        }
    if type_ == "vibrator":
        return {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0}
    if is_custom_type(type_):
        spec = _spec_dict(executor)
        di = spec["custom_di"] if "custom_di" in spec else 0
        do = spec["custom_do"] if "custom_do" in spec else 1
        return {"di": int(di), "do": int(do), "hs_di": 0, "hs_do": 0}
    return None


def count_executor_io(executor: Any) -> dict[str, int]:
    """按勾选加总一个执行器的 DI/DO。

    返回 di / do / hs_di / hs_do。hs_* 已经算进 di / do，只是单独标出高速点。

    伺服、电动推杆，以及 v1.15 的吸盘 / 变频 / 普通电机 / 加热 / 步进 / 振动器 / 自定义类型，
    用本函数的结果**替换**「每个 executor 算 1 个 DO」，不要再加一遍。
    伺服 spec.has_brake 不计入。刹车继电器由驱动器抱闸输出控制。
    气缸、输送机、阀、指示灯、急停仍返回全 0。调用方对气缸按单电控 1、双电控 2 计 DO，其余仍是一台 1 个 DO。

    旧伺服（没有 io_config.control_bus）：
      control_mode 含「脉冲」且没勾点 → 1 个高速 DO（取袋机「伺服输送」保持这个数）
      其它没勾的伺服 → 1 个普通 DO（v1.6 的「每个动作 1 DO」）
    一旦 control_bus 写成 bus 或 pulse，只按勾选加总，不再另加这 1 点。

    电动推杆没写 spec.actuator_mode 时，仍只计霍尔和伸出/缩回（v1.7）。
    写成 comm 则这几项都不计；pulse 只计原点 / 脉冲 / 方向；discrete 与旧口径相同。
    """
    ex = executor if isinstance(executor, dict) else {}
    type_ = ex.get("type") if isinstance(ex.get("type"), str) else ""
    raw_cfg = ex.get("io_config") if isinstance(ex.get("io_config"), dict) else {}
    explicit = raw_cfg.get("control_bus") if raw_cfg.get("control_bus") in ("bus", "pulse") else ""

    def flag(key: str) -> bool:
        return raw_cfg.get(key) is True

    if type_ == ELECTRIC_ACTUATOR_TYPE:
        mode = _spec_text(ex, "actuator_mode")
        if mode == "comm":
            return _zero_io()
        if mode == "pulse":
            hs_do = int(flag("do_pulse"))
            return {
                "di": int(flag("di_home")),
                "do": hs_do + int(flag("do_direction")),
                "hs_di": 0,
                "hs_do": hs_do,
            }
        hs = int(flag("hs_di_1")) + int(flag("hs_di_2"))
        do = int(flag("do_extend")) + int(flag("do_retract"))
        return {"di": hs, "do": do, "hs_di": hs, "hs_do": 0}

    formula = _formula_io(ex, type_)
    if formula is not None:
        return formula

    if type_ != "servo":
        return _zero_io()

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
    v1.14：速度可标为「由寄存器设定」（speed_source="register"），speed_register 记
    寄存器地址或用途说明（地址没定可留空，由写程序的 agent 安排）。旧数据两键缺省
    视为固定值，原样兼容。
    """
    if not isinstance(raw, dict):
        return None
    mode = raw.get("mode") if raw.get("mode") in MOTION_MODES else ""
    target = _clean_free_number(raw.get("target"))
    speed = _clean_free_number(raw.get("speed"))
    speed_source = "register" if raw.get("speed_source") == "register" else ""
    speed_register = raw.get("speed_register").strip() if isinstance(raw.get("speed_register"), str) else ""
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
        and not speed_source and not speed_register
    ):
        return None
    return {
        "mode": mode,
        "target": target,
        "unit": unit,
        "position_ref": position_ref,
        "speed": speed,
        "speed_source": speed_source,
        "speed_register": speed_register,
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
    spec = _merge_specs(executors)
    if spec:
        merged["spec"] = spec
    return merged


def _merge_specs(executors: list[dict[str, Any]]) -> dict[str, Any]:
    """同一台设备上 spec 取并集。空的控制方式不要被「通讯」盖掉，否则旧勾选会被当成 0。"""
    out: dict[str, Any] = {}
    for key in SPEC_BOOL_KEYS:
        if key == "break_only":
            continue
        if any(_spec_flag(ex, key) for ex in executors):
            out[key] = True
    # 整台都是单独的破真空阀才保持 1 个 DO。有一步是吸盘，破真空并进这台，按 2 个 DO。
    break_flags = [_spec_flag(ex, "break_only") for ex in executors]
    if break_flags and all(break_flags):
        out["break_only"] = True
    if any(break_flags):
        out["vacuum_break"] = True

    modes = [_spec_text(ex, "actuator_mode") for ex in executors]
    filled = [mode for mode in modes if mode]
    if filled and len(filled) == len(modes):
        if "discrete" in filled:
            out["actuator_mode"] = "discrete"
        elif "pulse" in filled:
            out["actuator_mode"] = "pulse"
        elif all(mode == "comm" for mode in filled):
            out["actuator_mode"] = "comm"

    speeds = [_spec_text(ex, "speed_mode") for ex in executors]
    speed_filled = [mode for mode in speeds if mode]
    if "multi" in speed_filled:
        out["speed_mode"] = "multi"
    elif "analog" in speed_filled:
        out["speed_mode"] = "analog"
    elif speed_filled and len(speed_filled) == len(speeds) and all(mode == "comm" for mode in speed_filled):
        out["speed_mode"] = "comm"

    directions = [_spec_text(ex, "direction_mode") for ex in executors]
    if "reversible" in directions:
        out["direction_mode"] = "reversible"
    elif "single" in directions:
        out["direction_mode"] = "single"

    temps = [_spec_text(ex, "temp_control") for ex in executors]
    if temps and all(mode == "meter" for mode in temps):
        out["temp_control"] = "meter"
    elif "plc" in temps:
        out["temp_control"] = "plc"

    for key in SPEC_COUNT_KEYS:
        numbers = []
        for ex in executors:
            value = _spec_dict(ex).get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                numbers.append(value)
        if numbers:
            out[key] = max(numbers)
    return out


def _detection_counts(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    signal = item.get("signal_type") if isinstance(item.get("signal_type"), str) else ""
    alias = item.get("signal_alias") if isinstance(item.get("signal_alias"), str) else ""
    kind = item.get("type") if isinstance(item.get("type"), str) else ""
    if not signal and not alias and not kind:
        return False
    if "模拟" in signal:
        return False
    return True


def _detection_di(node: dict[str, Any]) -> int:
    raw = node.get("detections")
    if not isinstance(raw, list):
        return 0
    return sum(1 for item in raw if _detection_counts(item))


def _index_nodes(nodes: Any) -> dict[int, dict[str, Any]]:
    by_id: dict[int, dict[str, Any]] = {}
    if not isinstance(nodes, list):
        return by_id
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_id = _as_int(node.get("node_id"))
        if node_id is not None:
            by_id[node_id] = node
    return by_id


def _link_root(node: Any, by_id: dict[int, dict[str, Any]]) -> Optional[dict[str, Any]]:
    """顺着关联走到链尾。这一步自己就是链尾、或没有关联 → None。"""
    if not isinstance(node, dict) or not by_id:
        return None
    root = root_node(list(by_id.values()), node)
    if not isinstance(root, dict) or root is node:
        return None
    return root


def _first_exec_type(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    for executor in _typed_executors(node):
        type_ = executor.get("type")
        if isinstance(type_, str) and type_:
            return type_
    return ""


def _vacuum_role_flags(executor: Any) -> dict[str, bool]:
    flags: dict[str, bool] = {}
    if _spec_flag(executor, "break_only"):
        flags["break_only"] = True
    if _spec_flag(executor, "vacuum_break"):
        flags["vacuum_break"] = True
    return flags


def _counted_executor(node: Any, executor: dict[str, Any], by_id: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """关联步按链尾的类型计点。不改节点上存着的类型。"""
    root = _link_root(node, by_id)
    if root is None:
        return executor
    followed = _first_exec_type(root)
    own = executor.get("type") if isinstance(executor.get("type"), str) else ""
    if not followed or followed == own:
        return executor
    copied = dict(executor)
    copied["type"] = followed
    if followed == "cylinder":
        copied["control_mode"] = ""
    if followed == "vacuum" and not _vacuum_role_flags(copied):
        for source in _typed_executors(root):
            inherited = _vacuum_role_flags(source)
            if inherited:
                spec = dict(_spec_dict(copied))
                spec.update(inherited)
                copied["spec"] = spec
                break
    return copied


def _cylinder_link_hides_detections(node: Any, by_id: dict[int, dict[str, Any]]) -> bool:
    """关联到气缸的步骤不编辑检测。已经存着的检测按这一台的端来计，不删。"""
    if not isinstance(node, dict) or node.get("type") != "step":
        return False
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    related = _as_int(flow.get("related_action_id"))
    if related is None:
        return False
    ref = by_id.get(related)
    return _is_cylinder_linked(node, ref, by_id)


def _linked_cylinder_implied_end(
    node: Any,
    by_id: dict[int, dict[str, Any]],
    labels: dict[str, str],
) -> Optional[str]:
    """关联气缸步上、别名对不上端的检测，按动作方向算哪一端。

    同方向 = 被关联那一步的端；反方向 = 对面那一端。
    被关联的那一步只有一条对得上的检测时用它，两条都有或一条都没有时 A 端是伸出。
    没填方向的旧数据不归到某一端。
    """
    if not _cylinder_link_hides_detections(node, by_id):
        return None
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    direction = flow.get("action_direction")
    if direction not in ("same", "reverse"):
        return None
    related = _as_int(flow.get("related_action_id"))
    ref = by_id.get(related) if related is not None else None
    anchor = _anchor_end(ref, labels)
    return _other_end(anchor) if direction == "reverse" else anchor


def _grouped_detection_di(by_id: dict[int, dict[str, Any]], groups: dict[int, list[int]]) -> int:
    """按条计 DI。同一台气缸的同一端只计一次。

    关联步上已经存着的检测不删。
    停止，以及等加热温度到达的步骤，整步检测都不另计。
    不是气缸的同方向步骤仍整步沿用，不另计。
    气缸关联步：带 cylinder_end、或别名以「端名称到位」结尾的，算那一端。
    对不上的，按这一步的方向归到一端（同方向用被关联步的端，反方向用对面）。
    这一台已经有这一端就跳过，否则这一端计一次。没填方向的仍按每条计。
    检测区还开着的关联步（反方向的非气缸、伺服换了位置）仍按每条计。
    """
    count = 0
    for member_ids in groups.values():
        labels = _group_cylinder_labels(by_id, member_ids)
        seen_ends: set[str] = set()
        implied: list[str] = []
        for node_id in member_ids:
            node = by_id[node_id]
            if _is_heater_wait(node, by_id):
                continue
            flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
            hides = _cylinder_link_hides_detections(node, by_id)
            if inherits_linked_detection(node, list(by_id.values())) and (
                flow.get("action_direction") in ("stop", "home") or not hides
            ):
                continue
            raw = node.get("detections")
            if not isinstance(raw, list):
                continue
            for item in raw:
                if not _detection_counts(item):
                    continue
                end = which_cylinder_end(item, labels)
                if end:
                    if end not in seen_ends:
                        seen_ends.add(end)
                        count += 1
                    continue
                implied_end = _linked_cylinder_implied_end(node, by_id, labels) if hides else None
                if implied_end:
                    implied.append(implied_end)
                    continue
                count += 1
        for end in implied:
            if end in seen_ends:
                continue
            seen_ends.add(end)
            count += 1
    return count


def _plain_output(type_: str, nodes: list[dict[str, Any]]) -> bool:
    if type_ in CHECKLIST_IO_TYPES:
        return False
    return any(node.get("function") in ("actuator_output", "alarm_output") for node in nodes)


def plain_output_points(type_: str, executors: list[dict[str, Any]]) -> tuple[int, int]:
    """一台普通执行机构的 (DO, cylinder_valve_do)。

    气缸：单电控或没写控制方式是 1，双电控是 2。组里有一步写成双电控就按 2。
    阀仍是 1，并且计入 cylinder_valve_do。其它类型第二个数是 0。
    """
    if type_ == "cylinder":
        dual = False
        for ex in executors:
            mode = ex.get("control_mode") if isinstance(ex.get("control_mode"), str) else ""
            if mode.strip() == "双电控":
                dual = True
                break
        points = 2 if dual else 1
        return points, points
    if type_ == "valve":
        return 1, 1
    return 1, 0


def inherits_linked_detection(node: Any, nodes: Any = None) -> bool:
    """这一步的检测是不是沿用被关联步骤的，因而不另计 DI。

    只藏不删：调用方跳过计数即可，不要清掉本步的 detections[]。
    没写 action_direction 的旧数据返回 False，检测仍按每条各计（v1.8 口径）。
    action_direction 为 stop 时也返回 True：停止步不另计检测，不管 same_position。
    传入 nodes 时，关联步按链尾的类型判断要不要问同一位置。
    """
    if not isinstance(node, dict):
        return False
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    if _as_int(flow.get("related_action_id")) is None:
        return False
    if flow.get("action_direction") in ("stop", "home"):
        return True
    if flow.get("action_direction") != "same":
        return False
    types = []
    by_id = _index_nodes(nodes) if nodes is not None else {}
    if by_id:
        root = _link_root(node, by_id)
        if root is not None:
            followed = _first_exec_type(root)
            if followed:
                types.append(followed)
    if not types:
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
    关联步的类型跟着链尾那一台（#30 → #10 → #5 用 #5）。自己存的旧类型不另算一台，也不另加输出。
    勾选类（伺服、电动推杆）和 v1.15 的公式类型把组内各步取并集，每个点只计一次。
    输送机、阀、指示灯、急停仍是每台 1 个 DO。气缸单电控 1 个 DO，双电控 2 个，并计入 cylinder_valve_do。

    检测元件：反方向各计各的。气缸关联步按端归并：对得上的算那一端，
    对不上的按方向归到一端（同方向 = 被关联步的端，反方向 = 对面）。
    同一台同一端只计一次；这一端还没有检测时，关联步上留着的那条要计。
    不是气缸时，同方向且沿用对方检测的本步 detections[] 不另计 DI
    （数据还在节点上）。停止（stop）这一步的检测也不另计。没填动作方向的旧数据仍按每条反馈各计。
    气缸自动生成的伸出/缩回检测（cylinder_end）在同一台里只计一次，不和勾选再加一遍。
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

    total["di"] += _grouped_detection_di(by_id, groups)

    def add_checklist(executor: dict[str, Any]) -> None:
        counted = count_executor_io(executor)
        total["di"] += counted["di"]
        total["do"] += counted["do"]
        total["hs_di"] += counted["hs_di"]
        total["hs_do"] += counted["hs_do"]

    def add_plain(type_: str, executors: list[dict[str, Any]]) -> None:
        points, valve_points = plain_output_points(type_, executors)
        total["do"] += points
        total["cylinder_valve_do"] += valve_points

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
                if type_ in CHECKLIST_IO_TYPES or is_gated_formula_type(type_):
                    if type_ in CHECKLIST_IO_TYPES or _plain_output(type_, [member]):
                        add_checklist(executor)
                elif _plain_output(type_, [member]):
                    add_plain(type_, [executor])
            continue
        by_type: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
        for member, executor in typed:
            counted = _counted_executor(member, executor, by_id)
            type_ = counted.get("type") if isinstance(counted.get("type"), str) else ""
            by_type.setdefault(type_, []).append((member, counted))
        for type_, pairs in by_type.items():
            total["devices"] += 1
            owners = [member for member, _executor in pairs]
            executors = [executor for _member, executor in pairs]
            if type_ in CHECKLIST_IO_TYPES or is_gated_formula_type(type_):
                if type_ in CHECKLIST_IO_TYPES or _plain_output(type_, owners):
                    add_checklist(_merge_checklist_executor(executors))
            elif _plain_output(type_, owners):
                add_plain(type_, executors)

    return total


def _nodes_in_component(nodes: list[Any], node_id: int) -> list[dict[str, Any]]:
    by_id: dict[int, dict[str, Any]] = {}
    for node in nodes:
        if not isinstance(node, dict):
            continue
        nid = _as_int(node.get("node_id"))
        if nid is not None:
            by_id[nid] = node
    if node_id not in by_id:
        return []
    parent = {nid: nid for nid in by_id}

    def find(nid: int) -> int:
        while parent[nid] != nid:
            parent[nid] = parent[parent[nid]]
            nid = parent[nid]
        return nid

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for nid, node in by_id.items():
        flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
        related = _as_int(flow.get("related_action_id"))
        if related is not None and related in by_id and related != nid:
            union(nid, related)
    root = find(node_id)
    return [node for nid, node in by_id.items() if find(nid) == root]


def cylinder_end_labels(executor: Any) -> dict[str, str]:
    """A 端 / B 端显示名。没填时是伸出 / 缩回。不改已经写在检测上的别名。"""
    labels = dict(CYLINDER_END_DEFAULT)
    if _spec_text(executor, "end_a_name"):
        labels["extend"] = _spec_text(executor, "end_a_name")
    if _spec_text(executor, "end_b_name"):
        labels["retract"] = _spec_text(executor, "end_b_name")
    return labels


def _group_cylinder_labels(by_id: dict[int, dict[str, Any]], member_ids: list[int]) -> dict[str, str]:
    labels = dict(CYLINDER_END_DEFAULT)
    for node_id in member_ids:
        node = by_id[node_id]
        root = _link_root(node, by_id)
        if root is not None and _first_exec_type(root) != "cylinder":
            continue
        for executor in _typed_executors(node):
            if executor.get("type") != "cylinder":
                continue
            if _spec_text(executor, "end_a_name"):
                labels["extend"] = _spec_text(executor, "end_a_name")
            if _spec_text(executor, "end_b_name"):
                labels["retract"] = _spec_text(executor, "end_b_name")
    return labels


def _component_cylinder(nodes: list[Any], node_id: int) -> Optional[dict[str, Any]]:
    by_id = _index_nodes(nodes)
    chosen: Optional[dict[str, Any]] = None
    for node in _nodes_in_component(nodes, node_id):
        root = _link_root(node, by_id)
        if root is not None and _first_exec_type(root) != "cylinder":
            continue
        for executor in _typed_executors(node):
            if executor.get("type") != "cylinder":
                continue
            chosen = executor
            if _spec_text(executor, "end_a_name") or _spec_text(executor, "end_b_name"):
                return executor
    return chosen


def which_cylinder_end(item: Any, labels: Optional[dict[str, str]] = None) -> Optional[str]:
    """这条检测属于哪一端。带 cylinder_end 的以标记为准。

    否则看别名是不是以「端名称到位」结尾。名称还是默认时，下降到位 / 上升到位
    这类手填别名也认成对应的一端，避免再自动加一条。
    """
    if not isinstance(item, dict):
        return None
    tagged = item.get("cylinder_end")
    if tagged in CYLINDER_ENDS:
        return tagged
    alias = item.get("signal_alias") if isinstance(item.get("signal_alias"), str) else ""
    kind = item.get("type") if isinstance(item.get("type"), str) else ""
    alias = alias.strip()
    if kind.strip() != "磁性开关" or not alias:
        return None
    use = labels or dict(CYLINDER_END_DEFAULT)
    ranked = sorted(use.items(), key=lambda pair: len(pair[1] or ""), reverse=True)
    for end, label in ranked:
        if label and alias.endswith(label + "到位"):
            return end
    configured = {label for label in use.values() if label}
    for end, words in CYLINDER_END_ALIASES.items():
        for word in sorted(words, key=len, reverse=True):
            if word in configured:
                continue
            if alias.endswith(word + "到位"):
                return end
    return None


def detection_is_cylinder_end(item: Any, end: str, labels: Optional[dict[str, str]] = None) -> bool:
    """这条检测是不是这台气缸的这一端。手填的磁性开关只要名字对得上就算。"""
    if end not in CYLINDER_ENDS:
        return False
    return which_cylinder_end(item, labels) == end


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _strip_end_words(text: str, labels: dict[str, str]) -> str:
    words = list(CYLINDER_END_STRIP)
    for label in labels.values():
        if label and label not in words:
            words.append(label)
    words.sort(key=len, reverse=True)
    out = text.strip()
    changed = True
    while changed and out:
        changed = False
        for word in words:
            for suffix in (word + "到位", word):
                if word and len(out) > len(suffix) and out.endswith(suffix):
                    out = out[: -len(suffix)].rstrip(" -_")
                    changed = True
                    break
            if changed:
                break
    return out


def executor_device_name(executor: Any) -> str:
    """执行器上填的器件名称。没填或不是字符串 = 空。不从步骤名猜。"""
    if not isinstance(executor, dict):
        return ""
    name = executor.get("device_name")
    return name.strip() if isinstance(name, str) else ""


def root_node(nodes: Any, node: Any) -> Any:
    """顺着 related_action_id 走到没有再关联的那一步。环或断链停在当前步。"""
    if not isinstance(nodes, list) or not isinstance(node, dict):
        return node
    by_id: dict[int, dict[str, Any]] = {}
    for item in nodes:
        if not isinstance(item, dict):
            continue
        node_id = _as_int(item.get("node_id"))
        if node_id is not None:
            by_id[node_id] = item
    current = node
    seen: set[int] = set()
    while isinstance(current, dict):
        node_id = _as_int(current.get("node_id"))
        if node_id is None or node_id in seen:
            break
        seen.add(node_id)
        flow = current.get("flow") if isinstance(current.get("flow"), dict) else {}
        related = _as_int(flow.get("related_action_id"))
        if related is None or related not in by_id or related == node_id:
            break
        current = by_id[related]
    return current


def root_device_name(nodes: Any, node: Any) -> str:
    """这一台的器件名称，只认根步骤上填的那一个。关联步自己存的名字不采用。"""
    root = root_node(nodes, node)
    if not isinstance(root, dict):
        return ""
    raw = root.get("executors")
    if not isinstance(raw, list):
        return ""
    for executor in raw:
        name = executor_device_name(executor)
        if name:
            return name
    return ""


def _library_device_name(devices: Any, device_id: str) -> str:
    if not device_id or not isinstance(devices, list):
        return ""
    for dev in devices:
        if isinstance(dev, dict) and dev.get("device_id") == device_id:
            name = dev.get("name")
            return name.strip() if isinstance(name, str) else ""
    return ""


def cylinder_alias_prefix(
    node: Any,
    executor: Any,
    labels: Optional[dict[str, str]] = None,
    devices: Any = None,
    nodes: Any = None,
) -> str:
    """到位别名的前缀。填了器件名称就用它。已有别名不在这里改。"""
    use = labels or dict(CYLINDER_END_DEFAULT)
    ex = executor if isinstance(executor, dict) else {}
    named = root_device_name(nodes, node) or executor_device_name(ex)
    device_id = ex.get("device_id") if isinstance(ex.get("device_id"), str) else ""
    library_name = _library_device_name(devices, device_id.strip())
    model = ex.get("model").strip() if isinstance(ex.get("model"), str) else ""
    step = ""
    if isinstance(node, dict) and isinstance(node.get("name"), str):
        step = node["name"].strip()
    if named:
        picked = named
    elif library_name and _has_cjk(library_name):
        picked = library_name
    elif model and _has_cjk(model):
        picked = model
    else:
        picked = step
    stripped = _strip_end_words(picked, use)
    return stripped or "气缸"


def cylinder_end_alias(
    node: Any,
    executor: Any,
    end: str,
    devices: Any = None,
    nodes: Any = None,
) -> str:
    labels = cylinder_end_labels(executor)
    name = labels.get(end) or CYLINDER_END_DEFAULT.get(end, "")
    return cylinder_alias_prefix(node, executor, labels, devices, nodes) + name + "到位"


def _cylinder_source_label(executor: Any) -> str:
    if isinstance(executor, dict) and isinstance(executor.get("model"), str) and executor["model"].strip():
        return executor["model"].strip()
    return "气缸"


def _other_end(end: str) -> str:
    return "retract" if end == "extend" else "extend"


def _anchor_end(node: Any, labels: dict[str, str]) -> str:
    """被关联的那一步代表哪一端。只有一条对得上时用它，否则 A 端。"""
    if not isinstance(node, dict):
        return "extend"
    raw = node.get("detections")
    hits: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            end = which_cylinder_end(item, labels)
            if end and end not in hits:
                hits.append(end)
    if len(hits) == 1:
        return hits[0]
    return "extend"


def _find_end_alias(nodes: list[Any], node_id: int, end: str, labels: dict[str, str]) -> str:
    for node in _nodes_in_component(nodes, node_id):
        raw = node.get("detections")
        if not isinstance(raw, list):
            continue
        for item in raw:
            if which_cylinder_end(item, labels) != end:
                continue
            alias = item.get("signal_alias") if isinstance(item, dict) else ""
            if isinstance(alias, str) and alias.strip():
                return alias.strip()
    return ""


def _is_cylinder_linked(node: Any, ref: Any, by_id: Optional[dict[int, dict[str, Any]]] = None) -> bool:
    if not isinstance(node, dict) or node.get("type") != "step":
        return False
    if isinstance(by_id, dict):
        root = _link_root(node, by_id)
        if root is not None:
            return _first_exec_type(root) == "cylinder"
    for owner in (node, ref):
        if not isinstance(owner, dict):
            continue
        for executor in _typed_executors(owner):
            if executor.get("type") == "cylinder":
                return True
    return False


def _is_heater_wait(node: Any, by_id: dict[int, dict[str, Any]]) -> bool:
    if not isinstance(node, dict):
        return False
    if node.get("type") != "decision" and node.get("function") != "status_feedback":
        return False
    root = _link_root(node, by_id)
    if root is None:
        return False
    return _first_exec_type(root) == "heater"


def heater_display_name(node: Any) -> str:
    if not isinstance(node, dict):
        return "加热"
    name = node.get("name") if isinstance(node.get("name"), str) else ""
    if name.strip():
        return name.strip()
    for executor in _typed_executors(node):
        if executor.get("type") != "heater":
            continue
        model = executor.get("model") if isinstance(executor.get("model"), str) else ""
        if model.strip():
            return model.strip()
    return "加热"


def linked_wait_text(nodes: Any, node: Any, devices: Any = None) -> str:
    """关联步上只读的一行。不新建检测，也不另计点。"""
    if not isinstance(nodes, list) or not isinstance(node, dict):
        return ""
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    related = _as_int(flow.get("related_action_id"))
    if related is None:
        return ""
    by_id = _index_nodes(nodes)
    ref = by_id.get(related)
    if _is_heater_wait(node, by_id):
        root = _link_root(node, by_id)
        return "等待：" + heater_display_name(root if isinstance(root, dict) else ref) + "温度到达"
    if not _is_cylinder_linked(node, ref, by_id):
        return ""
    node_id = _as_int(node.get("node_id"))
    if node_id is None:
        return ""
    cylinder = _component_cylinder(nodes, node_id)
    labels = cylinder_end_labels(cylinder)
    source = _cylinder_source_label(cylinder)
    direction = flow.get("action_direction")
    if direction not in ("same", "reverse"):
        return "已关联气缸 " + source + "。选择动作方向后，这里显示要等的到位信号。"
    anchor = _anchor_end(ref, labels)
    end = _other_end(anchor) if direction == "reverse" else anchor
    alias = _find_end_alias(nodes, node_id, end, labels)
    if not alias:
        alias = cylinder_end_alias(ref or node, cylinder, end, devices, nodes)
    return "等待：" + alias + "（来自气缸 " + source + "）"


def ensure_cylinder_end_detection(nodes: Any, node_id: int, end: str, devices: Any = None) -> bool:
    """勾上某一端检测时调用。这一台已经有对得上的磁性开关就不加第二条。

    新的那条写在当前节点上，并带 cylinder_end，方便取消勾选时只删自动加的。
    已有别名不改写。返回 True 表示新加了一条。
    """
    if end not in CYLINDER_ENDS or not isinstance(nodes, list):
        return False
    target = None
    for node in nodes:
        if isinstance(node, dict) and _as_int(node.get("node_id")) == node_id:
            target = node
            break
    if target is None:
        return False
    cylinder = _component_cylinder(nodes, node_id)
    labels = cylinder_end_labels(cylinder)
    for node in _nodes_in_component(nodes, node_id):
        raw = node.get("detections")
        if not isinstance(raw, list):
            continue
        for item in raw:
            if detection_is_cylinder_end(item, end, labels):
                return False
    alias = cylinder_end_alias(target, cylinder, end, devices, nodes)
    detection = normalize_detection({
        "type": "磁性开关",
        "signal_alias": alias,
        "signal_type": "DI常开",
        "cylinder_end": end,
    })
    raw = target.get("detections")
    if not isinstance(raw, list):
        raw = []
        target["detections"] = raw
    raw.append(detection)
    return True


def remove_auto_cylinder_end(nodes: Any, node_id: int, end: str) -> list[int]:
    """取消勾选时，只删带 cylinder_end 的那条。手填的磁性开关留着。"""
    if end not in CYLINDER_ENDS or not isinstance(nodes, list):
        return []
    changed: list[int] = []
    for node in _nodes_in_component(nodes, node_id):
        raw = node.get("detections")
        if not isinstance(raw, list):
            continue
        kept = []
        removed = False
        for item in raw:
            if isinstance(item, dict) and item.get("cylinder_end") == end:
                removed = True
                continue
            kept.append(item)
        if removed:
            node["detections"] = kept
            nid = _as_int(node.get("node_id"))
            if nid is not None:
                changed.append(nid)
    return changed


def _clean_positive_number(value: Any) -> Optional[int | float]:
    """大于 0 的数。布尔、空、非数字丢掉。整数值保持整数。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")) or value <= 0:
            return None
        if value.is_integer():
            return int(value)
        return value
    if isinstance(value, int):
        if value > 0:
            return value
        return None
    return None


def _clean_positive_int(value: Any) -> Optional[int]:
    number = _clean_positive_number(value)
    if isinstance(number, int) and not isinstance(number, bool) and number >= 1:
        return number
    return None


def heater_unit_count_of(detection: Any) -> int:
    """温度检测的加热单元数量。没写或无效 = 1。不参与 DI 计数。"""
    if isinstance(detection, dict):
        count = _clean_positive_int(detection.get("heater_unit_count"))
        if count is not None:
            return count
    return 1


def unit_power_w_of(detection: Any) -> int | float:
    """温度检测的单根功率（W）。没写或无效 = 600。不参与 DI 计数。"""
    if isinstance(detection, dict):
        power = _clean_positive_number(detection.get("unit_power_w"))
        if power is not None:
            return power
    return 600


def _detail_text(value: Any) -> str:
    """检测附加字段：字符串去空白；数字写成数字的文本；其余当没填。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return ""
        if value.is_integer():
            return str(int(value))
        return str(value)
    return ""


def _migrate_detection_type(raw: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """旧类型改成 v1.14 的类型。默认值只补空键，不覆盖已填内容。"""
    old = raw.get("type") if isinstance(raw.get("type"), str) else ""
    old = old.strip()
    details = {key: _detail_text(raw.get(key)) for key in DETECTION_DETAIL_KEYS}
    mapped = DETECTION_TYPE_MIGRATION.get(old)
    if mapped is None:
        return old, details
    canonical, defaults = mapped
    for key, value in defaults.items():
        if not details.get(key):
            details[key] = value
    return canonical, details


def _clean_legacy_executor(raw: Any) -> Optional[dict[str, Any]]:
    """执行器上放不下检测字段的残留。空的不写。"""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    params = raw.get("parameters")
    if isinstance(params, dict) and params:
        out["parameters"] = dict(params)
    model = raw.get("model")
    if isinstance(model, str) and model.strip():
        out["model"] = model.strip()
    mode = raw.get("control_mode")
    if isinstance(mode, str) and mode.strip():
        out["control_mode"] = mode.strip()
    io_config = raw.get("io_config")
    if isinstance(io_config, dict) and io_config:
        out["io_config"] = dict(io_config)
    motion = raw.get("motion")
    if isinstance(motion, dict) and motion:
        out["motion"] = dict(motion)
    return out or None


def detection_from_executor(raw: Any) -> dict[str, Any]:
    """把误放在执行器里的温控表 / 气压表 / 光电传感器收成一条检测。不丢型号和信号。"""
    source = raw if isinstance(raw, dict) else {}
    part = source.get("part_model") if isinstance(source.get("part_model"), str) else ""
    model = source.get("model") if isinstance(source.get("model"), str) else ""
    part = part.strip()
    model = model.strip()
    det: dict[str, Any] = {
        "device_id": source.get("device_id") if isinstance(source.get("device_id"), str) else "",
        "type": source.get("type") if isinstance(source.get("type"), str) else "",
        "part_model": part or model,
        "signal_alias": source.get("signal_alias") if isinstance(source.get("signal_alias"), str) else "",
        "signal_type": source.get("signal_type") if isinstance(source.get("signal_type"), str) else "",
    }
    for key in DETECTION_DETAIL_KEYS:
        if key in source:
            det[key] = source.get(key)
    legacy: dict[str, Any] = {}
    if model and part and model != part:
        legacy["model"] = model
    params = source.get("parameters")
    if isinstance(params, dict) and params:
        legacy["parameters"] = dict(params)
    mode = source.get("control_mode")
    if isinstance(mode, str) and mode.strip():
        legacy["control_mode"] = mode.strip()
    io_config = source.get("io_config")
    if isinstance(io_config, dict) and io_config:
        legacy["io_config"] = dict(io_config)
    motion = source.get("motion")
    if isinstance(motion, dict) and motion:
        legacy["motion"] = dict(motion)
    prior = _clean_legacy_executor(source.get("legacy_executor"))
    if prior:
        for key, value in prior.items():
            legacy.setdefault(key, value)
    if legacy:
        det["legacy_executor"] = legacy
    return det


def split_sensor_executors(executors: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """传感器类执行器挪到检测列表。其它执行器原样留在原列表（尚未做字段清洗）。"""
    kept: list[dict[str, Any]] = []
    moved: list[dict[str, Any]] = []
    if not isinstance(executors, list):
        return kept, moved
    for item in executors:
        if not isinstance(item, dict):
            continue
        type_ = item.get("type") if isinstance(item.get("type"), str) else ""
        if type_.strip() in SENSOR_EXECUTOR_TYPES:
            moved.append(detection_from_executor(item))
        else:
            kept.append(item)
    return kept, moved


def normalize_detection(raw: Any, *, include_device_id: bool = True) -> dict[str, Any]:
    """检测条目收成稳定键集，并完成 v1.14 类型迁移。

    与当前类型无关的附加字段写成空串，不把压力量程留在光电上。
    已经填过的适用字段保留。legacy_executor 仅在非空时保留。
    """
    source = raw if isinstance(raw, dict) else {}
    type_, details = _migrate_detection_type(source)
    applicable = DETECTION_FIELDS_BY_TYPE.get(type_, ("measured_object",))
    out: dict[str, Any] = {}
    if include_device_id:
        device_id = source.get("device_id")
        if isinstance(device_id, str):
            out["device_id"] = device_id.strip()
        elif device_id is None:
            out["device_id"] = ""
        else:
            out["device_id"] = str(device_id)
    part = source.get("part_model")
    alias = source.get("signal_alias")
    signal = source.get("signal_type")
    out["type"] = type_
    out["part_model"] = part.strip() if isinstance(part, str) else ""
    out["signal_alias"] = alias.strip() if isinstance(alias, str) else ""
    out["signal_type"] = signal.strip() if isinstance(signal, str) else ""
    for key in DETECTION_DETAIL_KEYS:
        out[key] = details[key] if key in applicable else ""
    if type_ == "温度":
        count = _clean_positive_int(source.get("heater_unit_count"))
        if count is not None:
            out["heater_unit_count"] = count
        power = _clean_positive_number(source.get("unit_power_w"))
        if power is not None:
            out["unit_power_w"] = power
    end = source.get("cylinder_end")
    if end in CYLINDER_ENDS:
        out["cylinder_end"] = end
    fields = clean_field_bag(source.get("fields"))
    if fields:
        out["fields"] = fields
    legacy = _clean_legacy_executor(source.get("legacy_executor"))
    if legacy:
        out["legacy_executor"] = legacy
    return out


def normalize_entry_device(raw: Any) -> dict[str, Any]:
    """前置条件器件与检测同一套类型和附加字段，但不写 device_id。"""
    return normalize_detection(raw, include_device_id=False)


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
    raw_entries = flow.get("entry_devices")
    if isinstance(raw_entries, list):
        flow["entry_devices"] = [
            normalize_entry_device(item) for item in raw_entries if isinstance(item, dict)
        ]
    else:
        flow["entry_devices"] = []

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
