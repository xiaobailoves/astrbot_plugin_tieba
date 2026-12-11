"""回帖接口使用到的 protobuf 定义。

aiotieba 4.8.0 起移除了 add_post，相关 pb2 文件不再随库发布，因此这里
保留一份内置副本；运行时会优先复用 aiotieba 已加载的同名描述符。
"""
