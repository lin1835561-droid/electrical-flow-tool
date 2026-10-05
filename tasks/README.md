# Task Buffer — 多Agent协作任务缓冲池

> 本目录是Claude（Manager）与WorkBuddy（Executor）的**共享工作通道**。
> 两个实例通过读写这里实现任务传递，无需网络通信。

## 目录结构

```
D:\Projects\electrical-flow-tool\tasks/
├── active/          ← Manager把要做的Task写在这里，WorkBuddy从这里取
├── review_log/      ← Manager验收结论写在这里
└── done/            ← WorkBuddy完成报告写在这里
```

## 状态流转

```
Manager写Task → tasks/active/task-xxx.md    [TODO]
                    │
              WorkBuddy读取并执行
                    │
                    ▼
            tasks/done/task-xxx-done.json   [DONE]
                    │
              Manager验收
                    │
               ┌────┴────┐
               │         │
             pass       fail
               │         │
             DONE     tasks/active/task-xxx-fix.md [FIX]
                                    │
                              WorkBuddy修正后重写done报告
```
