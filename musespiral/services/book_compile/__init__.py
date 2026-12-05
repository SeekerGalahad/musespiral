"""成书编译管线（01 §三：Build Profile → 预检 → 管线 → 写出器）。

包结构（依赖方向只向下：写盘归 job body，写出器只产字节）：

  profile     内置编译配置 + 用户覆盖解析（book.yaml::compile_profiles）
  preflight   编译前预检（error → job 直接失败；warning → 确认框列出）
  pipeline    Scene → Join → Manuscript 三段式（纯计算，text → text）
  txt/epub3/docx/pdf   各格式写出器（EPUB 纯标准库；DOCX/PDF 走 `book` 可选依赖组）
  service     job body：读节点 → 预检 → 管线 → 写出 → 落盘 + manifest

本文件不做 re-export：`preflight` 等名字同时是子模块名与函数名，包属性
re-export 会遮蔽子模块（`from .preflight import preflight` 后包属性变成函数）。
调用方显式写 `from .preflight import preflight`。
"""
