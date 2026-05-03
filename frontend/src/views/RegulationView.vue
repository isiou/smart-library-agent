<script setup>
import { ref, onMounted } from 'vue'
import { useAuthStore } from '../stores/auth'
import { searchRegulations, createRegulation, updateRegulation, deleteRegulation } from '../api/regulations'
import AppIcon from '../components/common/AppIcon.vue'

const authStore = useAuthStore()

const regulations = ref([])
const total = ref(0)
const loading = ref(false)
const error = ref(null)
const query = ref('')
const category = ref('')
const selectedReg = ref(null)

// Form state
const showForm = ref(false)
const editingReg = ref(null)
const formData = ref({ title: '', content: '', category: 'borrowing', effective_date: '' })
const formError = ref('')
const formSaving = ref(false)

const categories = ['', 'borrowing', 'conduct', 'hours', 'membership']
const categoryLabels = {
  '': '全部分类',
  borrowing: '借阅规则',
  conduct: '行为规范',
  hours: '开放时间',
  membership: '会员制度',
}

onMounted(() => {
  doSearch()
})

async function doSearch() {
  loading.value = true
  error.value = null
  try {
    const data = await searchRegulations({ q: query.value, category: category.value, size: 20 })
    regulations.value = data.items
    total.value = data.total
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '搜索失败'
  } finally {
    loading.value = false
  }
}

// --- Admin: Form handlers ---

function openNewForm() {
  editingReg.value = null
  formData.value = { title: '', content: '', category: 'borrowing', effective_date: '' }
  formError.value = ''
  showForm.value = true
}

function openEditForm(reg) {
  editingReg.value = reg
  formData.value = {
    title: reg.title,
    content: reg.content,
    category: reg.category,
    effective_date: reg.effective_date || '',
  }
  formError.value = ''
  showForm.value = true
}

async function handleSave() {
  if (!formData.value.title || !formData.value.content) {
    formError.value = '标题和内容不能为空'
    return
  }
  formSaving.value = true
  formError.value = ''
  try {
    const body = { ...formData.value }
    if (!body.effective_date) body.effective_date = null
    if (editingReg.value) {
      await updateRegulation(editingReg.value.id, body)
    } else {
      await createRegulation(body)
    }
    showForm.value = false
    doSearch()
  } catch (e) {
    formError.value = e.response?.data?.detail || e.message || '保存失败'
  } finally {
    formSaving.value = false
  }
}

async function handleDelete(reg) {
  if (!confirm(`确定要删除「${reg.title}」吗？此操作不可撤销。`)) return
  try {
    await deleteRegulation(reg.id)
    if (selectedReg.value?.id === reg.id) selectedReg.value = null
    doSearch()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '删除失败'
  }
}
</script>

<template>
  <div class="regulation-page">
    <div class="search-bar">
      <input
        v-model="query"
        type="text"
        class="form-input search-input"
        placeholder="搜索规章制度..."
        @keydown.enter="doSearch"
      />
      <select v-model="category" class="form-select" style="width: auto">
        <option v-for="c in categories" :key="c" :value="c">{{ categoryLabels[c] }}</option>
      </select>
      <button class="btn btn-primary" @click="doSearch">搜索</button>
      <button v-if="authStore.isAdmin" class="btn btn-secondary" @click="openNewForm">+ 新建规章</button>
    </div>

    <div v-if="loading" class="status-msg">搜索中...</div>
    <div v-else-if="error" class="status-msg error">
      <span>{{ error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="doSearch">重试</button>
    </div>
    <div v-else-if="regulations.length === 0" class="empty-state">
      <AppIcon name="clipboard-list" :size="40" />
      <p>未找到相关规章制度</p>
    </div>

    <div v-else class="reg-list">
      <div v-for="reg in regulations" :key="reg.id" class="reg-card">
        <div class="card-main" @click="selectedReg = reg">
          <div class="reg-header">
            <h3>{{ reg.title }}</h3>
            <span class="badge badge-info">{{ categoryLabels[reg.category] || reg.category }}</span>
          </div>
          <p class="reg-preview">
            {{ reg.content?.slice(0, 200) }}{{ reg.content?.length > 200 ? '...' : '' }}
          </p>
          <div class="reg-footer">
            <span v-if="reg.effective_date">生效日期: {{ reg.effective_date }}</span>
          </div>
        </div>
        <div v-if="authStore.isAdmin" class="card-actions">
          <button class="btn btn-ghost btn-sm" @click.stop="openEditForm(reg)">编辑</button>
          <button class="btn btn-ghost btn-sm btn-del" @click.stop="handleDelete(reg)">删除</button>
        </div>
      </div>
    </div>

    <!-- Detail modal -->
    <teleport to="body">
      <div v-if="selectedReg" class="modal-overlay" @click.self="selectedReg = null">
        <div class="modal-panel" style="max-width: 700px">
          <h2 style="font-size: var(--text-xl); margin-bottom: 4px">{{ selectedReg.title }}</h2>
          <span class="badge badge-info" style="margin-bottom: 16px; display: inline-block">
            {{ categoryLabels[selectedReg.category] || selectedReg.category }}
          </span>
          <div class="reg-content">{{ selectedReg.content }}</div>
          <div class="modal-actions">
            <span
              v-if="selectedReg.effective_date"
              style="color: var(--color-text-muted); font-size: var(--text-sm)"
            >
              生效日期: {{ selectedReg.effective_date }}
            </span>
            <div class="modal-btns">
              <button
                v-if="authStore.isAdmin"
                class="btn btn-secondary"
                @click="
                  selectedReg = null
                  openEditForm(selectedReg)
                "
              >
                编辑
              </button>
              <button class="btn btn-secondary" @click="selectedReg = null">关闭</button>
            </div>
          </div>
        </div>
      </div>
    </teleport>

    <!-- Form modal -->
    <teleport to="body">
      <div v-if="showForm" class="modal-overlay" @click.self="showForm = false">
        <div class="modal-panel" style="max-width: 600px">
          <h2 style="margin-bottom: var(--space-4)">{{ editingReg ? '编辑规章' : '新建规章' }}</h2>
          <div class="form-group">
            <label>标题</label>
            <input v-model="formData.title" class="form-input" placeholder="请输入标题" />
          </div>
          <div class="form-group">
            <label>分类</label>
            <select v-model="formData.category" class="form-select">
              <option v-for="c in categories.slice(1)" :key="c" :value="c">{{ categoryLabels[c] }}</option>
            </select>
          </div>
          <div class="form-group">
            <label>生效日期</label>
            <input v-model="formData.effective_date" type="date" class="form-input" />
          </div>
          <div class="form-group">
            <label>内容</label>
            <textarea
              v-model="formData.content"
              class="form-textarea"
              rows="10"
              placeholder="请输入规章内容"
            ></textarea>
          </div>
          <div v-if="formError" class="status-msg error" style="margin-bottom: var(--space-3)">
            {{ formError }}
          </div>
          <div class="modal-actions">
            <button class="btn btn-secondary" @click="showForm = false">取消</button>
            <button class="btn btn-primary" :disabled="formSaving" @click="handleSave">
              {{ formSaving ? '保存中...' : '保存' }}
            </button>
          </div>
        </div>
      </div>
    </teleport>
  </div>
</template>

<style scoped>
.regulation-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.search-bar {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.search-input {
  flex: 1;
  min-width: 200px;
}

.reg-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.reg-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  display: flex;
  transition: box-shadow var(--transition-fast);
}
.reg-card:hover {
  box-shadow: var(--shadow-md);
}
.card-main {
  flex: 1;
  padding: var(--space-5);
  cursor: pointer;
}
.card-actions {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  padding: var(--space-3) var(--space-4);
  border-left: 1px solid var(--color-border);
  background: var(--color-bg);
  border-radius: 0 var(--radius-lg) var(--radius-lg) 0;
}
.btn-sm {
  font-size: var(--text-xs);
  padding: 4px 12px;
}
.btn-del {
  color: var(--color-error);
}
.btn-del:hover {
  background: var(--color-error-bg);
}

.reg-header {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.reg-header h3 {
  font-size: var(--text-base);
  font-weight: 600;
  flex: 1;
}

.reg-preview {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.reg-footer {
  margin-top: var(--space-3);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.reg-content {
  font-size: var(--text-base);
  line-height: 1.8;
  white-space: pre-wrap;
  margin: var(--space-4) 0;
  color: var(--color-text);
}

.modal-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}
.modal-btns {
  display: flex;
  gap: var(--space-2);
}

@media (max-width: 767px) {
  .search-bar {
    flex-direction: column;
  }
  .search-bar .btn {
    width: 100%;
  }
  .card-actions {
    flex-direction: row;
    padding: var(--space-2) var(--space-4);
    border-left: none;
    border-top: 1px solid var(--color-border);
    border-radius: 0 0 var(--radius-lg) var(--radius-lg);
  }
}
</style>
