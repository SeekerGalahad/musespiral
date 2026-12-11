"""core/ai 包——任务路由分组与预设方案的 L2 纯常量/纯函数（Studio 2.0 Phase 1）。

- routing_groups.py：4 场景分组常量 ROUTING_GROUPS + 确定性归类
  group_tasks_for_ui（未列举的新任务落入兜底组，4 组并集恒等于 TASKS）+
  build_preset_routes（预设方案 → 全任务路由表，供设置面预览确认后
  经 set_routes_batch 一次落盘）。

纪律：本包零 I/O、零 infra/services/studio import（与 core/pipeline 同款
纯净门）。档案「是否本机」的判定由调用方（infra 层 is_local_endpoint）
完成后以 local_names 注入——core 不碰文件/网络，只做确定性归组。
"""
