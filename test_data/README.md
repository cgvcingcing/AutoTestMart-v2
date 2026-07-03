# test_data

该目录用于 AI-BDD 改造后的接口用例数据和参数化数据。

目录说明：

| 目录 | 作用 |
| --- | --- |
| `cases/` | 接口用例定义，例如 method、path/url、headers、body、assert |
| `datasets/` | 参数化数据集，例如正向、逆向、边界、异常数据 |
| `env/` | 真实环境配置，例如 base_url、headers、外置数据源路径 |
| `external_sources/` | 外置数据源示例，正式项目可在 `real.yaml` 中指向项目外路径 |
| `params/` | 运行期提取参数，例如 token、orderId、deliveryId |

当前 AI-BDD 主线统一使用 `test_data/`。接入真实业务时，将接口用例、参数化数据和运行期参数分别放入对应目录；也可以在 `test_data/env/real.yaml` 的 `data_sources` 中配置项目外 YAML/JSON/SQL 导出 JSON、CSV、Excel 数据源，并用 `dataset_templates` 自动展开多组 dataset。

注意：响应字段提取当前通过 Gherkin 通用步骤完成，例如 `保存响应字段 "$..id" 为 "id"`；case YAML 中的 `extract` 字段不会被执行器自动处理。
