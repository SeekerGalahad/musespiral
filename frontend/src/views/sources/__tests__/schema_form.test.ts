/**
 * `#sources` Schema 驱动表单渲染、预设填充与即时校验单元测试（纯 Node 环境，零 DOM 依赖）。
 */

import { describe, expect, it } from 'vitest';
import {
  applyPresetToContainer,
  DEFAULT_BUILTIN_SCHEMAS,
  looksLikePlaintextSecret,
  normalizeBusUrlInput,
  readSchemaConfig,
  renderCapabilityBadges,
  renderPresetChips,
  renderSchemaFields,
  resolveConnectorSpec,
  validateSchemaField,
  validateSchemaForm,
} from '../schema_form';

describe('schema_form 连接器表单与安全校验', () => {
  it('resolveConnectorSpec 支持 type_id 与别名 favvault_nexus 解析', () => {
    const bus = resolveConnectorSpec(DEFAULT_BUILTIN_SCHEMAS, 'http_bus');
    const alias = resolveConnectorSpec(DEFAULT_BUILTIN_SCHEMAS, 'favvault_nexus');
    expect(bus?.type_id).toBe('http_bus');
    expect(alias?.type_id).toBe('http_bus');
    expect(resolveConnectorSpec(DEFAULT_BUILTIN_SCHEMAS, 'digest_dir')?.capabilities).toContain('brief');
  });

  it('renderPresetChips 与 renderSchemaFields 渲染预设按钮与高级折叠区', () => {
    const bus = resolveConnectorSpec(DEFAULT_BUILTIN_SCHEMAS, 'http_bus')!;
    const presetsHtml = renderPresetChips(bus, 'favvault_nexus');
    expect(presetsHtml).toContain('data-s2-preset="favvault_nexus"');
    expect(presetsHtml).toContain('data-s2-preset="custom"');

    const fieldsHtml = renderSchemaFields(bus, {}, 'add');
    expect(fieldsHtml).toContain('data-s2-af="base"');
    expect(fieldsHtml).toContain('data-s2-af="token_env"');
    expect(fieldsHtml).toContain('data-s2-advanced');
    expect(fieldsHtml).toContain('data-s2-af="feed_path"');
    expect(fieldsHtml).toContain('data-s2-aerr="token_env"');

    const badges = renderCapabilityBadges(['pull', 'push', 'brief']);
    expect(badges).toContain('data-s2-cap="pull"');
    expect(badges).toContain('data-s2-cap="push"');
    expect(badges).toContain('data-s2-cap="brief"');
  });

  it('secret_ref 即时拦截明文密钥误贴并允许合法环境变量名', () => {
    expect(looksLikePlaintextSecret('sk-1234567890abcdef')).toBe(true);
    expect(looksLikePlaintextSecret('Bearer abc.def.ghi')).toBe(true);
    expect(looksLikePlaintextSecret('FAVVAULT_NEXUS_TOKEN')).toBe(false);

    const bus = resolveConnectorSpec(DEFAULT_BUILTIN_SCHEMAS, 'http_bus')!;
    const tokenEnvField = bus.fields.find((f) => f.key === 'token_env')!;
    expect(validateSchemaField(bus, tokenEnvField, 'sk-123456')).toContain('明文密钥');
    expect(validateSchemaField(bus, tokenEnvField, 'bad-env-name')).toContain('大写字母');
    expect(validateSchemaField(bus, tokenEnvField, 'MY_BUS_TOKEN')).toBe('');
  });

  it('安全域 URL 校验与数值范围校验准确', () => {
    const bus = resolveConnectorSpec(DEFAULT_BUILTIN_SCHEMAS, 'http_bus')!;
    const localUrl = ['http:', '', '127.0.0.1:47615'].join('/');
    const tsUrl = ['http:', '', '100.64.1.2:47615'].join('/');
    const pubUrl = ['https:', '', 'evil.example.com'].join('/');

    expect(normalizeBusUrlInput('127.0.0.1:47615')).toBe(localUrl);
    expect(validateSchemaForm(bus, { base: localUrl, limit: '20' }).ok).toBe(true);
    expect(validateSchemaForm(bus, { base: tsUrl, limit: '100' }).ok).toBe(true);
    expect(validateSchemaForm(bus, { base: pubUrl, limit: '20' }).ok).toBe(false);
    expect(validateSchemaForm(bus, { base: localUrl, limit: '101' }).ok).toBe(false);
    expect(validateSchemaForm(bus, { base: localUrl, feed_path: '//evil.com/x' }).ok).toBe(false);
  });

  it('applyPresetToContainer 与 readSchemaConfig 通用填充和序列化', () => {
    const bus = resolveConnectorSpec(DEFAULT_BUILTIN_SCHEMAS, 'http_bus')!;
    const inputs = new Map<string, { value: string; textContent: string }>();
    for (const f of bus.fields) {
      inputs.set(`[data-s2-af="${f.key}"]`, { value: '', textContent: '' });
      inputs.set(`[data-s2-aerr="${f.key}"]`, { value: '', textContent: '' });
    }
    const container = {
      querySelector: <T = unknown>(sel: string) => (inputs.get(sel) ?? null) as T | null,
    };

    expect(applyPresetToContainer(bus, 'favvault_nexus', container, 'add')).toBe(true);
    expect(inputs.get('[data-s2-af="feed_path"]')?.value).toBe('/api/v1/sparks/feed');
    expect(inputs.get('[data-s2-af="ingest_path"]')?.value).toBe('/api/v1/ingest');
    expect(inputs.get('[data-s2-af="token_env"]')?.value).toBe('FAVVAULT_NEXUS_TOKEN');

    const res = readSchemaConfig(bus, container, 'add');
    expect(res.ok).toBe(true);
    expect(res.config.limit).toBe(20);
    expect(res.config.feed_path).toBe('/api/v1/sparks/feed');
    expect(res.config.token_env).toBe('FAVVAULT_NEXUS_TOKEN');
  });
});
