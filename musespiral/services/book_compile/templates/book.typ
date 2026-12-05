// 成书 PDF 模板（01 §3.5：Typst，可选依赖 `book` 组）。
// 占位符由 services/book_compile/pdf.py 做字符串替换（避开 Typst 自身的 $…$ 数学区）：
//   {{TITLE}} {{AUTHOR}} {{LANG}} {{INTRO}} {{BODY}}
// CJK 字体走系统字体回退：PingFang SC（macOS）→ Noto Sans CJK SC / Source Han Sans（Linux）
// → serif 兜底；不嵌入字体文件。
#set document(title: "{{TITLE}}", author: "{{AUTHOR}}")
#set page(paper: "a4", margin: 2.2cm, numbering: "1")
#set text(font: ("PingFang SC", "Noto Sans CJK SC", "Source Han Sans", "serif"), size: 11pt, lang: "{{LANG}}")
#set par(justify: true, leading: 0.9em, first-line-indent: 2em)
#show heading.where(level: 1): it => pagebreak(weak: true) + it
#show heading.where(level: 1): set text(size: 20pt)
#show heading.where(level: 2): set text(size: 15pt)

// 书名页
#align(center)[
  #v(5cm)
  #text(size: 28pt, weight: "bold")[{{TITLE}}]
  #v(1em)
  #text(size: 13pt, fill: luma(90))[{{AUTHOR}}]
]
#pagebreak()

{{INTRO}}
{{BODY}}
