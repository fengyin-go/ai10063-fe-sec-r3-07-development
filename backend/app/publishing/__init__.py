"""S11 模板发布席子系统。

模块划分：

* ``corpus``   固定语料（强调 / 空段 / 无害未知标记 / 实体文本）唯一权威来源；
* ``policy``   按单份模板绑定许可与有效例外凭据进行 DOM 树策略回放；
* ``store``    模板、许可、审核人、凭据、候选、版本、样本与证据的状态流转；
* ``router``   ``/api/publish`` HTTP 接口与 ``/api/templates`` 别名。
"""

__all__ = ["corpus", "policy", "store", "router"]
