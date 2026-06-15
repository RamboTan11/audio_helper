import { useState, useRef } from 'react'
import { apiService } from './services/api'
import './App.css'

const PROCESS_STEPS = [
  { key: 'asr',       label: '语音识别', icon: '🎙' },
  { key: 'deepseek',  label: '地址提取', icon: '🧠' },
  { key: 'geocoding', label: '地理编码', icon: '📍' },
  { key: 'route',     label: '路线计算', icon: '🗺' },
  { key: 'synthesis', label: '推荐生成', icon: '✨' },
  { key: 'tts',       label: '语音合成', icon: '🔊' },
]

const STEP_TIMEOUT_MS = 15000 // 15秒超时判定为卡住

const STEP_ERROR_MESSAGES = {
  deepseek: '抱歉无法提取有效地址，请重新录音并描述清楚您和朋友的位置',
  geocoding: '地理编码失败，请检查网络后重试',
  route: '路线计算失败，请重试',
  synthesis: '推荐生成失败，请重试',
  tts: '语音合成失败，请重试',
  asr: '语音识别失败，请重试',
}

function StepIndicator({ completed, active, steps, failedSteps = [], errorMessages = {} }) {
  const row1 = steps.slice(0, 3)
  const row2 = steps.slice(3)

  const renderStep = (step, index, rowSteps) => {
    const done = completed.includes(step.key)
    const current = active === step.key
    const failed = failedSteps.includes(step.key)
    const isLast = index === rowSteps.length - 1
    const errorMsg = errorMessages[step.key] || STEP_ERROR_MESSAGES[step.key] || '处理失败'

    return (
      <div
        key={step.key}
        className={`step-item ${done ? 'done' : ''} ${current ? 'active' : ''} ${failed ? 'failed' : ''}`}
        title={failed ? errorMsg : ''}
      >
        <div className="step-dot">
          {failed ? '!' : (done ? '✓' : (index + 1))}
        </div>
        <span className="step-label">{step.label}</span>
        {!isLast && <div className="step-line" />}
      </div>
    )
  }

  return (
    <div className="step-indicator">
      <div className="step-row">
        {row1.map((step, i) => renderStep(step, i, row1))}
      </div>
      <div className="step-row step-row-2">
        {row2.map((step, i) => renderStep(step, i, row2))}
      </div>
      {failedSteps.length > 0 && (
        <div className="step-error-hint">
          <span className="step-error-icon">⚠</span>
          {STEP_ERROR_MESSAGES[failedSteps[0]] || '处理过程中出现问题，请重试'}
        </div>
      )}
    </div>
  )
}

function AddressCard({ label, address, geo, loading }) {
  return (
    <div className="address-card">
      <div className="address-card-header">{label}</div>
      {loading ? (
        <div className="address-loading">
          <span className="loading-dots"><span></span><span></span><span></span></span>
          <span className="address-loading-text">解析中...</span>
        </div>
      ) : address ? (
        <>
          <div className="address-raw">
            <span className="address-raw-label">提取地址</span>
            <span className="address-raw-value">{address}</span>
          </div>
          {geo ? (
            <div className="address-geo">
              <span className="address-geo-label">地理坐标</span>
              <span className="address-geo-value">
                {geo.formatted_address}
                <span className="address-coords">
                  ({geo.lng.toFixed(6)}, {geo.lat.toFixed(6)})
                </span>
              </span>
            </div>
          ) : (
            <div className="address-geo address-geo-empty">地理编码未成功</div>
          )}
        </>
      ) : (
        <div className="address-empty">未能识别</div>
      )}
    </div>
  )
}

function App() {
  const [isRecording, setIsRecording] = useState(false)
  const [isProcessing, setIsProcessing] = useState(false)
  const [error, setError] = useState('')

  const [asrText, setAsrText] = useState('')
  const [deepseekData, setDeepseekData] = useState(null)
  const [geocodingData, setGeocodingData] = useState(null)
  const [routeData, setRouteData] = useState(null)
  const [completedSteps, setCompletedSteps] = useState([])
  const [activeStep, setActiveStep] = useState(null)
  const [failedSteps, setFailedSteps] = useState([])
  const [stepErrorMessages, setStepErrorMessages] = useState({})

  const [synthesisText, setSynthesisText] = useState('')
  const [ttsFileId, setTtsFileId] = useState(null)
  const [audioUrl, setAudioUrl] = useState(null)
  const [isPlaying, setIsPlaying] = useState(false)
  const audioRef = useRef(null)

  const mediaRecorderRef = useRef(null)
  const audioChunksRef = useRef([])
  const stepTimeoutRef = useRef(null)
  const lastActiveStepRef = useRef(null)

  const clearResults = () => {
    setAsrText('')
    setDeepseekData(null)
    setGeocodingData(null)
    setRouteData(null)
    setCompletedSteps([])
    setActiveStep(null)
    setFailedSteps([])
    setStepErrorMessages({})
    setError('')
    setAudioUrl(null)
    setSynthesisText('')
    setTtsFileId(null)
    setIsPlaying(false)
    if (stepTimeoutRef.current) clearTimeout(stepTimeoutRef.current)
  }

  const markStepFailed = (stepKey) => {
    setFailedSteps(prev => {
      if (!prev.includes(stepKey)) {
        return [...prev, stepKey]
      }
      return prev
    })
  }

  const startStepTimeout = (stepKey) => {
    if (stepTimeoutRef.current) clearTimeout(stepTimeoutRef.current)
    lastActiveStepRef.current = stepKey
    stepTimeoutRef.current = setTimeout(() => {
      if (lastActiveStepRef.current === stepKey && activeStep === stepKey) {
        markStepFailed(stepKey)
        setError(`${getStepLabel(stepKey)}超时未响应，请检查服务或网络后重试`)
      }
    }, STEP_TIMEOUT_MS)
  }

  const clearStepTimeout = () => {
    if (stepTimeoutRef.current) {
      clearTimeout(stepTimeoutRef.current)
      stepTimeoutRef.current = null
    }
    lastActiveStepRef.current = null
  }

  const getStepLabel = (key) => {
    const step = PROCESS_STEPS.find(s => s.key === key)
    return step ? step.label : key
  }

  const startRecording = async () => {
    try {
      clearResults()
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mimeType = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : 'audio/mp4'
      const mediaRecorder = new MediaRecorder(stream, { mimeType })
      mediaRecorderRef.current = mediaRecorder
      audioChunksRef.current = []

      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) audioChunksRef.current.push(event.data)
      }
      mediaRecorder.onstop = async () => {
        stream.getTracks().forEach(track => track.stop())
        await sendAudio()
      }

      mediaRecorder.start()
      setIsRecording(true)
    } catch (err) {
      setError('无法访问麦克风，请检查权限设置')
    }
  }

  const stopRecording = () => {
    if (mediaRecorderRef.current && isRecording) {
      mediaRecorderRef.current.stop()
      setIsRecording(false)
    }
  }

  const sendAudio = async () => {
    if (audioChunksRef.current.length === 0) return

    setIsProcessing(true)
    setActiveStep('asr')
    startStepTimeout('asr')

    try {
      const audioBlob = new Blob(audioChunksRef.current, {
        type: MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : 'audio/mp4',
      })
      const formData = new FormData()
      formData.append('audio', audioBlob, 'recording.webm')

      const response = await apiService.postAudio(formData)

      clearStepTimeout()

      // 获取后端返回的步骤错误
      const stepErrors = response.step_errors || {}

      // ASR - 语音识别必定成功，否则不会到这里
      setAsrText(response.asr?.text || '')
      setCompletedSteps(['asr'])

      // 处理每个步骤的失败情况
      const newFailedSteps = []
      const errorMessages = []

      // DeepSeek - 地址提取
      if (stepErrors.deepseek) {
        newFailedSteps.push('deepseek')
        errorMessages.push(stepErrors.deepseek)
        setActiveStep('deepseek')
        // 如果地址提取失败，后续步骤都无法进行
        setActiveStep(null)
      } else if (response.deepseek) {
        setActiveStep('deepseek')
        setDeepseekData(response.deepseek)
        setCompletedSteps(['asr', 'deepseek'])

        // Geocoding - 地理编码
        if (stepErrors.geocoding) {
          newFailedSteps.push('geocoding')
          errorMessages.push(stepErrors.geocoding)
          setActiveStep('geocoding')
        } else if (response.geocoding) {
          setActiveStep('geocoding')
          setGeocodingData(response.geocoding)
          setCompletedSteps(prev => [...prev, 'geocoding'])

          // Route - 路线计算
          if (stepErrors.route) {
            newFailedSteps.push('route')
            errorMessages.push(stepErrors.route)
            setActiveStep('route')
          } else if (response.route) {
            setActiveStep('route')
            setRouteData(response.route)
            setCompletedSteps(prev => [...prev, 'route'])
          }
        }
      }

      // Synthesis - 推荐生成
      if (stepErrors.synthesis) {
        newFailedSteps.push('synthesis')
        errorMessages.push(stepErrors.synthesis)
        if (!activeStep) setActiveStep('synthesis')
      } else if (response.synthesis) {
        if (!activeStep) setActiveStep('synthesis')
        setSynthesisText(response.synthesis.text)
        setCompletedSteps(prev => [...prev, 'synthesis'])
      }

      // TTS - 语音合成
      if (stepErrors.tts) {
        newFailedSteps.push('tts')
        errorMessages.push(stepErrors.tts)
        if (!activeStep) setActiveStep('tts')
      } else if (response.tts && response.file_id) {
        if (!activeStep) setActiveStep('tts')
        setTtsFileId(response.file_id)
        setAudioUrl(`/api/audio/${response.file_id}`)
        setCompletedSteps(prev => [...prev, 'tts'])
      }

      // 设置失败步骤
      setFailedSteps(newFailedSteps)
      setStepErrorMessages(stepErrors)

      // 显示第一个错误消息作为主要提示
      if (errorMessages.length > 0) {
        setError(errorMessages[0])
      }

      setActiveStep(null)
    } catch (err) {
      clearStepTimeout()
      setActiveStep(null)
      setFailedSteps(['asr'])
      setError(err.message || '服务器处理失败，请稍后重试')
    } finally {
      setIsProcessing(false)
    }
  }

  const playAudio = () => {
    if (audioRef.current) {
      if (isPlaying) {
        audioRef.current.pause()
        audioRef.current.currentTime = 0
        setIsPlaying(false)
      } else {
        audioRef.current.play()
        setIsPlaying(true)
      }
    }
  }

  const handleMicClick = () => {
    if (isProcessing) return
    if (isRecording) stopRecording()
    else startRecording()
  }

  const hasResult = asrText || deepseekData

  return (
    <div className="container">
      <div className="card">
        <h1 className="title">位置相遇推荐助手</h1>
        <p className="subtitle">
          描述你和朋友各自的位置<br />
          我来帮你们找到最佳相遇地点
        </p>

        <div className="record-section">
          <button
            className={`mic-btn ${isRecording ? 'recording' : ''}`}
            onClick={handleMicClick}
            disabled={isProcessing}
            title={isRecording ? '点击停止' : '点击开始录音'}
          >
            {isRecording ? (
              <svg viewBox="0 0 24 24">
                <rect x="6" y="6" width="12" height="12" rx="2" />
              </svg>
            ) : (
              <svg viewBox="0 0 24 24">
                <path d="M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3zm-1-9c0-.55.45-1 1-1s1 .45 1 1v6c0 .55-.45 1-1 1s-1-.45-1-1V5zm6 6c0 2.76-2.24 5-5 5s-5-2.24-5-5H5c0 3.53 2.61 6.43 6 6.92V21h2v-3.08C16.39 17.43 19 14.53 19 11h-2z"/>
              </svg>
            )}
          </button>

          <div className="record-label">
            {isProcessing ? (
              <div className="loading-dots">
                <span></span><span></span><span></span>
              </div>
            ) : isRecording ? (
              <span className="recording-text">正在录音，点击停止...</span>
            ) : (
              <span>点击麦克风开始录音</span>
            )}
          </div>

          {isRecording && (
            <div className="waveform">
              {[...Array(7)].map((_, i) => <div key={i} className="waveform-bar" />)}
            </div>
          )}
        </div>

        {(isProcessing || hasResult) && (
          <StepIndicator
            completed={completedSteps}
            active={activeStep}
            steps={PROCESS_STEPS}
            failedSteps={failedSteps}
            errorMessages={stepErrorMessages}
          />
        )}

        {asrText && (
          <div className="result-section">
            <div className="result-label">
              <span className="result-label-icon">🎙</span>
              识别文本
            </div>
            <div className="result-text asr-text">{asrText}</div>
          </div>
        )}


        {routeData && (
          <div className="result-section">
            <div className="result-label">
              <span className="result-label-icon">🗺</span>
              路线信息
            </div>
            <div className="route-info">
              <div className="route-info-item">
                <span className="route-info-icon">📏</span>
                <span className="route-info-text">距离约 {routeData.distance_km} 公里</span>
              </div>
              <div className="route-info-item">
                <span className="route-info-icon">⏱</span>
                <span className="route-info-text">驾车约 {routeData.duration_minutes} 分钟</span>
              </div>
            </div>
          </div>
        )}

        {synthesisText && (
          <div className="result-section">
            <div className="result-label">
              <span className="result-label-icon">✨</span>
              推荐方案
            </div>
            <div className="result-text synthesis-text">{synthesisText}</div>
          </div>
        )}

        {audioUrl && (
          <div className="audio-player-section">
            <button
              className={`play-btn ${isPlaying ? 'playing' : ''}`}
              onClick={playAudio}
            >
              {isPlaying ? (
                <svg viewBox="0 0 24 24">
                  <rect x="6" y="6" width="12" height="12" rx="2" />
                </svg>
              ) : (
                <svg viewBox="0 0 24 24">
                  <path d="M8 5v14l11-7z"/>
                </svg>
              )}
            </button>
            <span className="play-label">{isPlaying ? '播放中...' : '点击播放语音'}</span>
            <audio
              ref={audioRef}
              src={audioUrl}
              onEnded={() => setIsPlaying(false)}
              onError={(e) => console.error('音频加载失败:', e)}
            />
          </div>
        )}

        {error && (
          <div className="error-text">{error}</div>
        )}
      </div>
    </div>
  )
}

export default App
