关联步上可能还存着过期的 type。计点必须跟链尾，不能把这份旧类型再算成另一台，否则 DO 会算重.

PR #17 已改成跟着链尾计，不改写节点上存着的类型。见 count_linked_executor_io 和 _counted_executor。