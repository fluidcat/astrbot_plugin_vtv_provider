import itertools

from astrbot.api import logger
from astrbot.api.star import Context, Star

from .provider import *

GLOBAL_CONFIG = None


class VTVProviderPlugin(Star):

    def __init__(self, context: Context):
        super().__init__(context)
        self.context = context
        global GLOBAL_CONFIG
        GLOBAL_CONFIG = context.get_config()

    async def initialize(self):
        # 强制预清理：在导入适配器前，无条件删除既有 http_endpoint 注册，确保干净状态
        try:
            import astrbot.core.provider.register as _core_reg
            _map = getattr(_core_reg, "provider_cls_map", None)
            _list = getattr(_core_reg, "provider_registry", None)
            for pname in providers:
                if _map is not None and (pname in _map):
                    del _map[pname]
                for i in reversed(range(len(_list))):
                    if _list[i].type == pname:
                        del _list[i]
                logger.debug(f"强制预清理：已移除 {pname} 既有注册。")
        except Exception:
            pass

        try:
            from .provider import dify_stt, yx520_tts
            self.inject_provider_config(stt_provider_type_name, dify_stt.dify_stt_config_display)
            self.inject_provider_config(tts_provider_type_name, yx520_tts.yx520_tts_config_display)

        except ImportError as e:
            logger.error(f"导入 {providers} 失败，请检查依赖是否安装: {e}")
            raise

    async def terminate(self):
        for p in itertools.chain(self.context.get_all_stt_providers(), self.context.get_all_tts_providers()):
            pm = p.meta()
            if pm.type in providers:
                await self.context.provider_manager.terminate_provider(pm.id)

    def inject_provider_config(self, provider_type_name, config):
        try:
            from astrbot.core.config.default import CONFIG_METADATA_2

            path = [("provider_group", dict), ("metadata", dict), ("provider", dict), ("items", dict)]
            items = CONFIG_METADATA_2
            if not all(isinstance(items := items.get(k), t) for k, t in path):
                return
            for k, v in config.items():
                items[k] = v
            logger.debug(f"已为 {provider_type_name} 适配器注入字段元数据")
        except Exception as expt:
            logger.debug(f"注入 {provider_type_name} 字段元数据失败: {expt}")
