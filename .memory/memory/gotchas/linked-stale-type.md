关联步上可能还存着过期的 type。计点必须跟链尾，不能把这份旧类型再算成另一台，否则 DO 会算重.

链尾是真空、关联步自己没有 break_only / vacuum_break 时，计点沿用链尾的这两个标志。这样单独的通大气阀即使下一步还存着 valve，也是 1 个 DO；旧的 vacuum_break 加关联阀仍是 2 个 DO。不改写节点上存着的类型。见 count_linked_executor_io 和 _counted_executor。