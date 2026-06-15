const API_BASE_URL = ''

class ApiService {
  async postAudio(formData) {
    const response = await fetch(`${API_BASE_URL}/api/audio`, {
      method: 'POST',
      body: formData,
    })

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}))
      throw new Error(errorData.message || `请求失败: ${response.status}`)
    }

    return response.json()
  }
}

export const apiService = new ApiService()
