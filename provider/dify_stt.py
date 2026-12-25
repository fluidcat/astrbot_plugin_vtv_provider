import os
import uuid

from astrbot.core import logger
from astrbot.core.provider.entities import ProviderType
from astrbot.core.provider.provider import STTProvider
from astrbot.core.provider.register import register_provider_adapter
from astrbot.core.utils.astrbot_path import get_astrbot_data_path
from astrbot.core.utils.io import download_file
from astrbot.core.utils.tencent_record_helper import tencent_silk_to_wav
from . import stt_provider_type_name as provider_type_name
from ..main import GLOBAL_CONFIG

try:
    from astrbot.core.utils.dify_api_client import DifyAPIClient
except ImportError:
    from astrbot.core.agent.runners.dify.dify_api_client import DifyAPIClient


dify_stt_instance_config_template = {
    "id": "dify_stt_default",  # 实例id
    "type": provider_type_name,
    "provider": "dify",  # 平台类型
    "provider_type": "speech_to_text",
    "enable": False,
    "dify_stt_api_key": "",
    "dify_stt_api_base": "https://api.dify.ai/v1",
    "dify_stt_workflow_output_key": "text",
    "dify_stt_workflow_input_key": "audio",
    "dify_stt_timeout": "120",
    "hint": "请确保你在 AstrBot 里设置的 输入输出 和 Dify 里面workflow定义的一致！"
}
dify_stt_config_display = {
    "dify_stt_api_key": {
        "description": "API Key",
        "type": "string",
        "hint": "Dify API Key。此项必填。",
    },
    "dify_stt_api_base": {
        "description": "API Base URL",
        "type": "string",
        "hint": "Dify API Base URL。默认为 https://api.dify.ai/v1",
    },
    "dify_stt_workflow_output_key": {
        "description": "Dify Workflow 输出变量名",
        "type": "string",
        "hint": "Dify Workflow 输出变量名。默认为 text。",
    },
    "dify_stt_workflow_input_key": {
        "description": "Dify Workflow 输入变量名",
        "type": "string",
        "hint": "Dify Workflow 输入变量名，默认为 audio。",
    },
    "dify_stt_timeout": {
        "description": "STT超时时间",
        "type": "string",
        "hint": "STT超时时间。单位：秒。默认120",
    }
}


@register_provider_adapter(
    provider_type_name=provider_type_name,
    desc="Dify WorkFlow STT",
    provider_type=ProviderType.SPEECH_TO_TEXT,
    default_config_tmpl=dify_stt_instance_config_template,
    provider_display_name="Dify WorkFlow STT"
)
class DifySTT(STTProvider):

    def __init__(
            self,
            provider_config: dict,
            provider_settings: dict,
    ) -> None:
        super().__init__(provider_config, provider_settings)
        self.provider_config = provider_config
        self.provider_settings = provider_settings

        self.api_key = provider_config.get("dify_stt_api_key", "")
        if not self.api_key:
            raise Exception("Dify API Key 不能为空。")
        api_base = provider_config.get("dify_stt_api_base", "https://api.dify.ai/v1")
        self.timeout = provider_config.get("dify_stt_timeout", 120)
        if isinstance(self.timeout, str):
            self.timeout = int(self.timeout)

        self.workflow_output_key = provider_config.get(
            "dify_stt_workflow_output_key", "text"
        )
        self.workflow_input_key = provider_config.get(
            "dify_stt_workflow_input_key", "audio"
        )

        self.dify_client = DifyAPIClient(self.api_key, api_base)

    async def terminate(self):
        self.provider_config.update({"enable": False})
        if GLOBAL_CONFIG is not None:
            for p in GLOBAL_CONFIG.get("provider", []):
                if p.get("id") == self.provider_config.get("id"):
                    p.update({"enable": False})
                    GLOBAL_CONFIG.save_config()
                    break

        if self.dify_client:
            await self.dify_client.close()

    async def _is_silk_file(self, file_path):
        silk_header = b"SILK"
        with open(file_path, "rb") as f:
            file_header = f.read(8)

        if silk_header in file_header:
            return True
        else:
            return False

    async def get_text(self, audio_url: str) -> str:
        """only supports mp3, mp4, mpeg, m4a, wav, webm"""
        is_tencent = False

        if audio_url.startswith("http"):
            if "multimedia.nt.qq.com.cn" in audio_url:
                is_tencent = True

            name = str(uuid.uuid4())
            temp_dir = os.path.join(get_astrbot_data_path(), "temp")
            path = os.path.join(temp_dir, name)
            await download_file(audio_url, path)
            audio_url = path

        if not os.path.exists(audio_url):
            raise FileNotFoundError(f"文件不存在: {audio_url}")

        if audio_url.endswith(".amr") or audio_url.endswith(".silk") or is_tencent:
            is_silk = await self._is_silk_file(audio_url)
            if is_silk:
                logger.info("Converting silk file to wav ...")
                temp_dir = os.path.join(get_astrbot_data_path(), "temp")
                output_path = os.path.join(temp_dir, str(uuid.uuid4()) + ".wav")
                await tencent_silk_to_wav(audio_url, output_path)
                audio_url = output_path

        result = await self.audio_acr(audio_url, "astrbot_stt")
        return result

    async def audio_acr(self, file_path: str, session_id: str) -> str:
        file_json = await self.dify_client.file_upload(user=session_id, file_path=file_path)
        file_id = file_json.get("id", "")
        if not file_id:
            raise Exception("dify stt: 上传语音文件失败.")
        result = ""
        async for chunk in self.dify_client.workflow_run(
                inputs={
                    self.workflow_input_key: {
                        "type": "audio",
                        "transfer_method": "local_file",
                        "upload_file_id": file_id,
                    }
                },
                user=session_id,
                timeout=self.timeout,
        ):
            match chunk["event"]:
                case "workflow_started":
                    logger.info(
                        f"Dify 工作流(ID: {chunk['workflow_run_id']})开始运行。"
                    )
                case "node_finished":
                    logger.debug(
                        f"Dify 工作流节点(ID: {chunk['data']['node_id']} Title: {chunk['data'].get('title', '')})运行结束。"
                    )
                case "workflow_finished":
                    logger.info(f"Dify 工作流(ID: {chunk['workflow_run_id']})运行结束")
                    logger.debug(f"Dify 工作流结果：{chunk}")
                    if chunk["data"]["error"]:
                        logger.error(f"Dify 工作流出现错误：{chunk['data']['error']}")
                        raise Exception(
                            f"Dify 工作流出现错误：{chunk['data']['error']}"
                        )
                    if self.workflow_output_key not in chunk["data"]["outputs"]:
                        raise Exception(
                            f"Dify 工作流的输出不包含指定的键名：{self.workflow_output_key}"
                        )
                    result = chunk

        return result.get("data", {}).get("outputs", {}).get(self.workflow_output_key, "")
