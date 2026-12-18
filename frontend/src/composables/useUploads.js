// trace 上传控件状态:文件列表、已选文件与 Element Plus 回调。
// 文件大小上限来自 /api/limits;加载完成前不做客户端拦截(服务端仍会兜底)。

import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'

export function useUploads({ limits }) {
  const fileList = ref([])
  const selectedFile = ref(null)

  const uploadLimitBytes = computed(() =>
    limits.maxUploadMb ? limits.maxUploadMb * 1024 * 1024 : Infinity,
  )

  function onFileChange(uploadFile) {
    if (
      uploadFile.raw &&
      Number.isFinite(uploadLimitBytes.value) &&
      uploadFile.raw.size > uploadLimitBytes.value
    ) {
      ElMessage.error(
        `trace 文件超过 ${limits.maxUploadMb}MB 上限，请截取日志后重试。`,
      )
      selectedFile.value = null
      fileList.value = []
      return
    }
    selectedFile.value = uploadFile.raw || null
    fileList.value = uploadFile.raw ? [uploadFile] : []
  }

  function onFileRemove() {
    selectedFile.value = null
    fileList.value = []
  }

  function onFileExceed() {
    ElMessage.warning('一次只能上传一个 trace 文件，请先移除已选文件。')
  }

  return {
    fileList,
    selectedFile,
    uploadLimitBytes,
    onFileChange,
    onFileRemove,
    onFileExceed,
  }
}
