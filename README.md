# Audio Helper - 位置相遇推荐助手

一款智能语音应用，通过语音描述两个人的位置，自动计算并推荐双方见面的最佳中间地点。

## 功能特点

- 语音识别：实时录音并识别语音内容
- 智能地址提取：AI 自动从语音中提取双方位置
- 地理编码：高德地图 API 将地址转换为坐标
- 路线计算：计算两地之间的距离和预计时间
- 推荐生成：AI 根据情况给出见面地点建议
- 语音播报：TTS 技术朗读推荐结果

## 项目结构

```
audio_helper/
├── backend/                 # 后端服务
│   ├── main.py             # FastAPI 主入口
│   ├── asr_service.py      # 语音识别服务
│   ├── deepseek_service.py # Deepseek AI 服务
│   ├── tts_service.py      # 语音合成服务
│   ├── synthesis_service.py # 推荐生成服务
│   ├── amap_mcp_service.py # 高德地图 MCP 服务
│   ├── config.py           # 配置文件
│   └── requirements.txt    # Python 依赖
├── frontend/               # 前端应用
│   ├── src/
│   │   ├── App.jsx        # 主应用组件
│   │   └── services/api.js # API 服务
│   ├── package.json
│   └── vite.config.js
├── docs/                  # 文档
└── .env.example           # 环境变量模板
```

## 快速开始

### 1. 克隆项目

```bash
git clone https://github.com/RamboTan11/audio_helper.git
cd audio_helper
```

### 2. 配置环境变量

复制 `.env.example` 为 `.env` 并填写必要的 API 密钥：

```bash
# 后端目录
cp .env.example backend/.env

# 编辑 backend/.env，填入以下配置：
```

**必需的配置项：**

| 配置项 | 说明 | 获取方式 |
|--------|------|----------|
| `DASHSCOPE_API_KEY` | 阿里云百炼 API 密钥 | [阿里云百炼平台](https://bailian.console.aliyun.com/) |
| `DEEPSEEK_API_KEY` | Deepseek API 密钥 | [Deepseek 平台](https://platform.deepseek.com/) |
| `AMAP_MAPS_API_KEY` | 高德地图 Web API 密钥 | [高德开放平台](https://lbs.amap.com/) |

**可选配置项：**

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `AMAP_WEB_SERVICE_KEY` | 高德 Web 服务密钥 | 空 |
| `AMAP_MCP_URL` | 高德 MCP 服务地址 | 空 |
| `AMAP_GEOCODE_DEFAULT_CITY` | 地理编码默认城市 | 空 |

### 3. 安装后端依赖

```bash
cd backend
pip install -r requirements.txt
```

### 4. 安装前端依赖

```bash
cd frontend
npm install
```

### 5. 启动服务

**启动后端：**
```bash
cd backend
python main.py
```
后端服务将在 `http://localhost:8008` 启动

**启动前端（另开终端）：**
```bash
cd frontend
npm run dev
```
前端应用将在 `http://localhost:5173` 启动

### 6. 访问应用

打开浏览器访问 `http://localhost:5173`，点击录音按钮，说出你和朋友的位置即可。

## 使用示例

> "我在北京站，朋友在国贸地铁站"

系统会：
1. 识别你的语音内容
2. 提取出"北京站"和"国贸地铁站"两个地址
3. 计算两地之间的距离
4. 推荐一个中间的见面地点
5. 语音播报推荐结果

## API 接口

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/upload` | POST | 上传音频并处理 |
| `/api/audio/{file_id}` | GET | 获取合成的语音文件 |
| `/health` | GET | 健康检查 |

## 技术栈

- **后端**：FastAPI、Python
- **前端**：React、Vite
- **AI 服务**：Deepseek、阿里云百炼
- **地图服务**：高德地图 MCP

## 许可证

MIT License
