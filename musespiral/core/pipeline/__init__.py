"""core/pipeline 包——Studio 2.0 Phase 1 官方配方与预检的 L2 纯常量/纯函数。

- recipes.py：4 条冻结官方配方 BUILTIN_RECIPES + 12 内置插件展示元数据
  PLUGIN_DISPLAY_META（正典 C3：manifest.json extra=forbid 锁 hash，创作者
  友好文案一律住这里，不改插件包）；
- preflight.py：build_preflight_summary 纯函数（运行前透明预检摘要）。

纪律：本包零 I/O、零 infra/services/studio import（与 core/plugins 同款
纯净门）；路由接线（routing.py）与契约锁更新归 Integrator 收口单元。
"""
