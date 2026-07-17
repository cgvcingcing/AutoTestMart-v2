# api_specs

OpenAPI 文档放在 `api_specs/openapi/` 目录。

建议命名：

```text
api_specs/openapi/mall-app.openapi.yaml
api_specs/openapi/mall-order.openapi.yaml
api_specs/openapi/<your-service>.openapi.yaml
api_specs/openapi/<your-service>.openapi.json
```

当前主线目录默认不内置业务 OpenAPI。接入真实业务时，将对应服务的 OpenAPI 文档放入本目录。

OpenAPI 文档质量要求：

- 每个接口尽量提供 `operationId`。
- 每个接口尽量提供 `tags`、`summary`、`description`。
- requestBody 和 responses 尽量提供 schema。
- 请求和响应样本尽量写在 OpenAPI examples 字段中。
- 鉴权方式写入 securitySchemes。

这些信息会用于：

- AI 匹配 BDD 场景和接口。
- 生成接口用例模板。
- 生成正向、逆向、边界、异常测试数据。
- 运行 Schemathesis 契约测试。
