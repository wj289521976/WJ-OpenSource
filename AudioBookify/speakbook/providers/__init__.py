from .aliyun import AliyunProvider
from .base import TTSProvider, Voice
from .edge import EdgeProvider
from .tencent import TencentProvider
from .volc import VolcProvider

ALL_PROVIDERS = (EdgeProvider, VolcProvider, AliyunProvider, TencentProvider)
