<template>
  <div class="home-container">
    <!-- Top navigation -->
    <nav class="navbar">
      <div class="nav-brand">CIVILIZATION</div>
      <div class="nav-links">
        <a href="https://github.com/marcelusfernandes/civilization" target="_blank" rel="noopener noreferrer" class="github-link">
          {{ $t('nav.visitGithub') }} <span class="arrow">↗</span>
        </a>
      </div>
    </nav>

    <div class="main-content">
      <!-- Hero -->
      <section class="hero-section">
        <div class="hero-left">
          <div class="tag-row">
            <span class="orange-tag">{{ $t('home.tagline') }}</span>
            <span class="version-text">{{ $t('home.version') }}</span>
          </div>
          
          <h1 class="main-title">
            {{ $t('home.heroTitle1') }}<br>
            <span class="gradient-text">{{ $t('home.heroTitle2') }}</span>
          </h1>
          
          <div class="hero-desc">
            <p>
              <i18n-t keypath="home.heroDesc" tag="span" scope="global">
                <template #brand><span class="highlight-bold">{{ $t('home.heroDescBrand') }}</span></template>
                <template #agentScale><span class="highlight-orange">{{ $t('home.heroDescAgentScale') }}</span></template>
                <template #optimalSolution><span class="highlight-code">{{ $t('home.heroDescOptimalSolution') }}</span></template>
              </i18n-t>
            </p>
            <p class="slogan-text">
              {{ $t('home.slogan') }}<span class="blinking-cursor">_</span>
            </p>
          </div>
           
          <div class="decoration-square"></div>
        </div>
        
        <div class="hero-right">
          <!-- Logo -->
          <div class="logo-container">
            <img src="/civilization.svg" alt="Civilization" class="hero-logo" />
          </div>
          
          <button class="scroll-down-btn" @click="scrollToBottom">
            ↓
          </button>
        </div>
      </section>

      <!-- Two-column layout -->
      <section class="dashboard-section">
        <!-- Left column: status and workflow -->
        <div class="left-panel">
          <div class="panel-header">
            <span class="status-dot">■</span> {{ $t('home.systemStatus') }}
          </div>
          
          <h2 class="section-title">{{ $t('home.systemReady') }}</h2>
          <p class="section-desc">
            {{ $t('home.systemReadyDesc') }}
          </p>
          
          <!-- Metric cards -->
          <div class="metrics-row">
            <div class="metric-card">
              <div class="metric-value">{{ $t('home.metricLowCost') }}</div>
              <div class="metric-label">{{ $t('home.metricLowCostDesc') }}</div>
            </div>
            <div class="metric-card">
              <div class="metric-value">{{ $t('home.metricHighAvail') }}</div>
              <div class="metric-label">{{ $t('home.metricHighAvailDesc') }}</div>
            </div>
          </div>

          <!-- Simulation workflow -->
          <div class="steps-container">
            <div class="steps-header">
               <span class="diamond-icon">◇</span> {{ $t('home.workflowSequence') }}
            </div>
            <div class="workflow-list">
              <div class="workflow-item">
                <span class="step-num">01</span>
                <div class="step-info">
                  <div class="step-title">{{ $t('home.step01Title') }}</div>
                  <div class="step-desc">{{ $t('home.step01Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">02</span>
                <div class="step-info">
                  <div class="step-title">{{ $t('home.step02Title') }}</div>
                  <div class="step-desc">{{ $t('home.step02Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">03</span>
                <div class="step-info">
                  <div class="step-title">{{ $t('home.step03Title') }}</div>
                  <div class="step-desc">{{ $t('home.step03Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">04</span>
                <div class="step-info">
                  <div class="step-title">{{ $t('home.step04Title') }}</div>
                  <div class="step-desc">{{ $t('home.step04Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">05</span>
                <div class="step-info">
                  <div class="step-title">{{ $t('home.step05Title') }}</div>
                  <div class="step-desc">{{ $t('home.step05Desc') }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Right column: input console -->
        <div class="right-panel">
          <form class="console-box" novalidate @submit.prevent="startSimulation">
            <div class="console-section">
              <fieldset class="source-mode" :disabled="loading">
                <legend class="console-header">{{ $t('home.sourceMaterial') }}</legend>
                <div class="source-choices">
                  <label>
                    <input v-model="sourceType" type="radio" name="source-type" value="upload">
                    {{ $t('home.sourceUpload') }}
                  </label>
                  <label>
                    <input v-model="sourceType" type="radio" name="source-type" value="text">
                    {{ $t('home.sourcePaste') }}
                  </label>
                  <label>
                    <input v-model="sourceType" type="radio" name="source-type" value="prompt">
                    {{ $t('home.sourcePrompt') }}
                  </label>
                </div>
              </fieldset>

              <div v-if="sourceType === 'upload'" class="console-header">
                <span class="console-meta">{{ $t('home.supportedFormats') }}</span>
              </div>
              
              <div
                v-if="sourceType === 'upload'"
                class="upload-zone"
                :class="{ 'drag-over': isDragOver, 'has-files': files.length > 0 }"
                @dragover.prevent="handleDragOver"
                @dragleave.prevent="handleDragLeave"
                @drop.prevent="handleDrop"
                @click="triggerFileInput"
              >
                <input
                  ref="fileInput"
                  type="file"
                  multiple
                  accept=".pdf,.md,.markdown,.txt"
                  @change="handleFileSelect"
                  hidden
                  :disabled="loading"
                />
                
                <div v-if="files.length === 0" class="upload-placeholder">
                  <div class="upload-icon">↑</div>
                  <div class="upload-title">{{ $t('home.dragToUpload') }}</div>
                </div>
                
                <div v-else class="file-list">
                  <div v-for="(file, index) in files" :key="index" class="file-item">
                    <span class="file-icon">📄</span>
                    <span class="file-name">{{ file.name }}</span>
                    <button
                      type="button"
                      class="remove-btn"
                      :aria-label="$t('home.removeFile', { name: file.name })"
                      :disabled="loading"
                      @click.stop="removeFile(index)"
                    >×</button>
                  </div>
                </div>
                <button
                  type="button"
                  class="browse-files"
                  :disabled="loading"
                  :aria-describedby="validationError === 'api.requireFileUpload' ? 'source-form-error' : undefined"
                  @click.stop="triggerFileInput"
                >{{ $t('home.browseFiles') }}</button>
              </div>
              <div v-else-if="sourceType === 'text'" class="input-wrapper">
                <textarea
                  v-model="sourceText"
                  class="code-input"
                  :aria-label="$t('home.sourcePaste')"
                  :placeholder="$t('home.sourceTextPlaceholder')"
                  :aria-invalid="validationError === 'api.requireSourceText'"
                  :aria-describedby="validationError === 'api.requireSourceText' ? 'source-form-error' : undefined"
                  rows="6"
                  required
                  :disabled="loading"
                ></textarea>
              </div>
              <p v-else class="source-hint">{{ $t('home.sourcePromptHint') }}</p>
            </div>

            <!-- Divider -->
            <div class="console-divider">
              <span>{{ $t('home.inputParams') }}</span>
            </div>

            <!-- Input area -->
            <div class="console-section">
              <div class="console-header">
                <label for="simulation-requirement">{{ $t('home.simulationPrompt') }}</label>
              </div>
              <div class="input-wrapper">
                <textarea
                  id="simulation-requirement"
                  v-model="simulationRequirement"
                  class="code-input"
                  :placeholder="$t('home.promptPlaceholder')"
                  :aria-invalid="validationError === 'api.requireSimulationRequirement'"
                  :aria-describedby="validationError === 'api.requireSimulationRequirement' ? 'source-form-error' : undefined"
                  rows="6"
                  required
                  :disabled="loading"
                ></textarea>
                <div class="model-badge">{{ $t('home.engineBadge') }}</div>
              </div>
            </div>

            <!-- Start button -->
            <div class="console-section btn-section">
              <p v-if="validationError" id="source-form-error" class="validation-error" role="alert">
                {{ $t(validationError) }}
              </p>
              <button 
                class="start-engine-btn"
                type="submit"
                :disabled="loading"
              >
                <span v-if="!loading">{{ $t('home.startEngine') }}</span>
                <span v-else>{{ $t('home.initializing') }}</span>
                <span class="btn-arrow">→</span>
              </button>
            </div>
          </form>
        </div>
      </section>

      <!-- Project history -->
      <section v-if="legacyProjects.length || legacyError" class="legacy-projects">
        <h2>{{ $t('legacyRecovery.projects') }}</h2>
        <p v-if="legacyError" role="alert">{{ $t('legacyRecovery.listFailed') }}</p>
        <ul v-else>
          <li v-for="project in legacyProjects" :key="project.project_id">
            <RouterLink :to="{ name: 'LegacyRecovery', params: { projectId: project.project_id } }">
              {{ project.name }} · {{ project.project_id }}
            </RouterLink>
          </li>
        </ul>
      </section>
      <HistoryDatabase />
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { listLegacyProjects } from '../api/graph'
import { useRouter } from 'vue-router'
import { getPendingUpload, setPendingUpload } from '../store/pendingUpload'
import HistoryDatabase from '../components/HistoryDatabase.vue'

const router = useRouter()
const legacyProjects = ref([])
const legacyError = ref(false)

onMounted(async () => {
  try {
    const response = await listLegacyProjects()
    legacyProjects.value = response.data
  } catch {
    legacyError.value = true
  }
})

const draft = getPendingUpload()
const sourceType = ref(draft?.get('source_type') ?? 'upload')
const sourceText = ref(draft?.get('source_text') ?? '')
const simulationRequirement = ref(draft?.get('simulation_requirement') ?? '')
const files = ref(draft?.getAll('files') ?? [])

// State
const loading = ref(false)
const submitAttempted = ref(false)
const isDragOver = ref(false)

// File input reference
const fileInput = ref(null)

const validationError = computed(() => {
  if (!submitAttempted.value) return ''
  if (!simulationRequirement.value.trim()) return 'api.requireSimulationRequirement'
  if (sourceType.value === 'text' && !sourceText.value.trim()) return 'api.requireSourceText'
  if (sourceType.value === 'upload' && !files.value.length) return 'api.requireFileUpload'
  return ''
})

// Open the file picker
const triggerFileInput = () => {
  if (!loading.value) {
    fileInput.value?.click()
  }
}

// Handle selected files
const handleFileSelect = (event) => {
  const selectedFiles = Array.from(event.target.files)
  addFiles(selectedFiles)
}

// Handle drag and drop
const handleDragOver = (e) => {
  if (!loading.value) {
    isDragOver.value = true
  }
}

const handleDragLeave = (e) => {
  isDragOver.value = false
}

const handleDrop = (e) => {
  isDragOver.value = false
  if (loading.value) return
  
  const droppedFiles = Array.from(e.dataTransfer.files)
  addFiles(droppedFiles)
}

// Add files
const addFiles = (newFiles) => {
  const validFiles = newFiles.filter(file => {
    const ext = file.name.split('.').pop().toLowerCase()
    return ['pdf', 'md', 'markdown', 'txt'].includes(ext)
  })
  files.value.push(...validFiles)
}

// Remove a file
const removeFile = (index) => {
  files.value.splice(index, 1)
}

// Scroll to the bottom
const scrollToBottom = () => {
  window.scrollTo({
    top: document.body.scrollHeight,
    behavior: 'smooth'
  })
}

// Navigate immediately and make API requests on the project page
const startSimulation = async () => {
  submitAttempted.value = true
  if (validationError.value || loading.value) return

  loading.value = true
  setPendingUpload({
    sourceType: sourceType.value,
    files: files.value,
    sourceText: sourceText.value,
    simulationRequirement: simulationRequirement.value
  })
  try {
    await router.push({
      name: 'Process',
      params: { projectId: 'new' }
    })
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.legacy-projects {
  margin: 28px auto;
  padding: 24px 28px;
  width: min(1200px, 100% - 40px);
  border: 1px solid #ddd;
  overflow-wrap: anywhere;
}
.legacy-projects ul { padding-inline-start: 22px; }
.legacy-projects li { margin-block: 8px; }
.legacy-projects a { color: inherit; }

/* Global variables and reset */
.home-container {
  --black: #000000;
  --white: #FFFFFF;
  --orange: #FF4500;
  --gray-light: #F5F5F5;
  --gray-text: #666666;
  --border: #E5E5E5;
  /* 
    Use Space Grotesk for headings and JetBrains Mono for code and labels.
    The fonts are loaded in index.html.
  */
  --font-mono: 'JetBrains Mono', monospace;
  --font-sans: 'Space Grotesk', system-ui, sans-serif;
  min-height: 100vh;
  background: var(--white);
  font-family: var(--font-sans);
  color: var(--black);
}

/* Top navigation */
.navbar {
  height: 60px;
  background: var(--black);
  color: var(--white);
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 40px;
}

.nav-brand {
  font-family: var(--font-mono);
  font-weight: 800;
  letter-spacing: 1px;
  font-size: 1.2rem;
}

.nav-links {
  display: flex;
  align-items: center;
  gap: 16px;
}

.navbar :deep(.switcher-trigger) {
  color: var(--white);
  border-color: #888;
}

.github-link {
  color: var(--white);
  text-decoration: none;
  font-family: var(--font-mono);
  font-size: 0.9rem;
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 8px;
  transition: opacity 0.2s;
}

.github-link:hover {
  opacity: 0.8;
}

.arrow {
  font-family: sans-serif;
}

/* Main content */
.main-content {
  max-width: 1400px;
  margin: 0 auto;
  padding: 60px 40px;
}

/* Hero */
.hero-section {
  display: flex;
  justify-content: space-between;
  margin-bottom: 80px;
  position: relative;
}

.hero-left {
  flex: 1;
  padding-right: 60px;
}

.tag-row {
  display: flex;
  align-items: center;
  gap: 15px;
  margin-bottom: 25px;
  font-family: var(--font-mono);
  font-size: 0.8rem;
}

.orange-tag {
  background: var(--orange);
  color: var(--white);
  padding: 4px 10px;
  font-weight: 700;
  letter-spacing: 1px;
  font-size: 0.75rem;
}

.version-text {
  color: #999;
  font-weight: 500;
  letter-spacing: 0.5px;
}

.main-title {
  font-size: 4.5rem;
  line-height: 1.2;
  font-weight: 500;
  margin: 0 0 40px 0;
  letter-spacing: -2px;
  color: var(--black);
}

.gradient-text {
  background: linear-gradient(90deg, #000000 0%, #444444 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  display: inline-block;
}

.hero-desc {
  font-size: 1.05rem;
  line-height: 1.8;
  color: var(--gray-text);
  max-width: 640px;
  margin-bottom: 50px;
  font-weight: 400;
  text-align: justify;
}

.hero-desc p {
  margin-bottom: 1.5rem;
}

.highlight-bold {
  color: var(--black);
  font-weight: 700;
}

.highlight-orange {
  color: var(--orange);
  font-weight: 700;
  font-family: var(--font-mono);
}

.highlight-code {
  background: rgba(0, 0, 0, 0.05);
  padding: 2px 6px;
  border-radius: 2px;
  font-family: var(--font-mono);
  font-size: 0.9em;
  color: var(--black);
  font-weight: 600;
}

.slogan-text {
  font-size: 1.2rem;
  font-weight: 520;
  color: var(--black);
  letter-spacing: 1px;
  border-left: 3px solid var(--orange);
  padding-left: 15px;
  margin-top: 20px;
}

.blinking-cursor {
  color: var(--orange);
  animation: blink 1s step-end infinite;
  font-weight: 700;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

.decoration-square {
  width: 16px;
  height: 16px;
  background: var(--orange);
}

.hero-right {
  flex: 0.8;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-end;
}

.logo-container {
  width: 100%;
  display: flex;
  justify-content: flex-end;
  padding: 0 20px;
}

.hero-logo {
  max-width: 480px;
  width: 100%;
}

.scroll-down-btn {
  width: 40px;
  height: 40px;
  border: 1px solid var(--border);
  background: transparent;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  color: var(--orange);
  font-size: 1.2rem;
  transition: all 0.2s;
}

.scroll-down-btn:hover {
  border-color: var(--orange);
}

/* Two-column dashboard */
.dashboard-section {
  display: flex;
  gap: 60px;
  border-top: 1px solid var(--border);
  padding-top: 60px;
  align-items: flex-start;
}

.dashboard-section .left-panel,
.dashboard-section .right-panel {
  display: flex;
  flex-direction: column;
}

/* Left panel */
.left-panel {
  flex: 0.8;
}

.panel-header {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  color: #999;
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 20px;
}

.status-dot {
  color: var(--orange);
  font-size: 0.8rem;
}

.section-title {
  font-size: 2rem;
  font-weight: 520;
  margin: 0 0 15px 0;
}

.section-desc {
  color: var(--gray-text);
  margin-bottom: 25px;
  line-height: 1.6;
}

.metrics-row {
  display: flex;
  gap: 20px;
  margin-bottom: 15px;
}

.metric-card {
  border: 1px solid var(--border);
  padding: 20px 30px;
  min-width: 150px;
}

.metric-value {
  font-family: var(--font-mono);
  font-size: 1.8rem;
  font-weight: 520;
  margin-bottom: 5px;
}

.metric-label {
  font-size: 0.85rem;
  color: #999;
}

/* Simulation workflow */
.steps-container {
  border: 1px solid var(--border);
  padding: 30px;
  position: relative;
}

.steps-header {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  color: #999;
  margin-bottom: 25px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.diamond-icon {
  font-size: 1.2rem;
  line-height: 1;
}

.workflow-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.workflow-item {
  display: flex;
  align-items: flex-start;
  gap: 20px;
}

.step-num {
  font-family: var(--font-mono);
  font-weight: 700;
  color: var(--black);
  opacity: 0.3;
}

.step-info {
  flex: 1;
}

.step-title {
  font-weight: 520;
  font-size: 1rem;
  margin-bottom: 4px;
}

.step-desc {
  font-size: 0.85rem;
  color: var(--gray-text);
}

/* Right input console */
.right-panel {
  flex: 1.2;
}

.console-box {
  border: 1px solid #CCC; /* Outer border */
  padding: 8px; /* Padding for a double-border effect */
}

.console-section {
  padding: 20px;
}

.console-section.btn-section {
  padding-top: 0;
}

.console-header {
  display: flex;
  justify-content: space-between;
  margin-bottom: 15px;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: #666;
}

.source-mode {
  margin: 0 0 15px;
  padding: 0;
  border: 0;
}

.source-choices {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  font-family: var(--font-mono);
  font-size: 0.85rem;
}

.source-choices label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.source-choices input {
  margin: 0;
  accent-color: var(--black);
}

.source-hint {
  color: #555;
  font-size: 0.875rem;
  line-height: 1.5;
  margin: 0;
}

.upload-zone {
  border: 1px dashed #CCC;
  height: 200px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.3s;
  background: #FAFAFA;
}

.upload-zone.has-files {
  justify-content: flex-start;
}

.upload-zone:hover,
.upload-zone.drag-over {
  background: #F0F0F0;
  border-color: #999;
}

.upload-placeholder {
  text-align: center;
}

.upload-icon {
  width: 40px;
  height: 40px;
  border: 1px solid #DDD;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 0 auto 15px;
  color: #999;
}

.upload-title {
  font-weight: 500;
  font-size: 0.9rem;
  margin-bottom: 5px;
}

.browse-files {
  border: none;
  padding: 4px;
  background: none;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: #555;
  cursor: pointer;
  text-decoration: underline;
}

.file-list {
  width: 100%;
  padding: 15px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.file-item {
  display: flex;
  align-items: center;
  background: var(--white);
  padding: 8px 12px;
  border: 1px solid #EEE;
  font-family: var(--font-mono);
  font-size: 0.85rem;
}

.file-name {
  flex: 1;
  margin: 0 10px;
  overflow-wrap: anywhere;
}

.remove-btn {
  background: none;
  border: none;
  cursor: pointer;
  font-size: 1.2rem;
  color: #999;
}

.console-divider {
  display: flex;
  align-items: center;
  margin: 10px 0;
}

.console-divider::before,
.console-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: #EEE;
}

.console-divider span {
  padding: 0 15px;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  color: #BBB;
  letter-spacing: 1px;
}

.input-wrapper {
  position: relative;
  border: 1px solid #DDD;
  background: #FAFAFA;
}

.input-wrapper:focus-within {
  outline: 2px solid var(--black);
  outline-offset: 2px;
}

.code-input {
  width: 100%;
  border: none;
  background: transparent;
  padding: 20px;
  font-family: var(--font-mono);
  font-size: 0.9rem;
  line-height: 1.6;
  resize: vertical;
  outline: none;
  min-height: 150px;
}

.validation-error {
  margin: 0 0 10px;
  color: #a12820;
  font-size: 0.85rem;
}

.model-badge {
  position: absolute;
  bottom: 10px;
  right: 15px;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  color: #AAA;
}

.start-engine-btn {
  width: 100%;
  background: var(--black);
  color: var(--white);
  border: none;
  padding: 20px;
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 1.1rem;
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
  transition: all 0.3s ease;
  letter-spacing: 1px;
  position: relative;
  overflow: hidden;
}

/* Enabled state */
.start-engine-btn:not(:disabled) {
  background: var(--black);
  border: 1px solid var(--black);
  animation: pulse-border 2s infinite;
}

.start-engine-btn:hover:not(:disabled) {
  background: var(--orange);
  border-color: var(--orange);
  transform: translateY(-2px);
}

.start-engine-btn:active:not(:disabled) {
  transform: translateY(0);
}

.start-engine-btn:disabled {
  background: #E5E5E5;
  color: #999;
  cursor: not-allowed;
  transform: none;
  border: 1px solid #E5E5E5;
}

/* Subtle border pulse */
@keyframes pulse-border {
  0% { box-shadow: 0 0 0 0 rgba(0, 0, 0, 0.2); }
  70% { box-shadow: 0 0 0 6px rgba(0, 0, 0, 0); }
  100% { box-shadow: 0 0 0 0 rgba(0, 0, 0, 0); }
}

@media (max-width: 640px) {
  .navbar { padding: 0 16px; }
  .nav-brand { font-size: 0.95rem; letter-spacing: 0; }
  .nav-links { gap: 10px; }
  .github-link { font-size: 0.8rem; gap: 3px; }
  .main-content { padding: 36px 20px; }
  .logo-container { justify-content: center; padding: 0; }
  .tag-row { flex-wrap: wrap; gap: 8px; }
  .home-container .main-title { font-size: clamp(2rem, 9vw, 3rem); margin-bottom: 22px; }
  .metrics-row { gap: 10px; }
  .metric-card { min-width: 0; flex: 1; padding: 14px 10px; }
  .console-header { flex-wrap: wrap; gap: 6px; }
  .console-section { padding: 14px; }
  .console-section textarea { padding-bottom: 36px; }
}

/* Responsive layout */
@media (max-width: 1024px) {
  .dashboard-section {
    flex-direction: column;
    align-items: stretch;
  }
  
  .hero-section {
    flex-direction: column;
  }
  
  .hero-left {
    padding-right: 0;
    margin-bottom: 40px;
  }
  
  .hero-logo {
    max-width: 260px;
    margin-bottom: 20px;
  }
}
</style>

<style>
/* English locale adjustments (unscoped to target html[lang]) */
html[lang="en"] .main-title {
  font-size: 3.5rem;
  font-family: 'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  letter-spacing: -1px;
}

html[lang="en"] .hero-desc {
  text-align: left;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  letter-spacing: 0;
}

html[lang="en"] .slogan-text {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  letter-spacing: 0;
}

html[lang="en"] .tag-row {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

html[lang="en"] .navbar .nav-links {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

/* Left pane: system status + workflow */
html[lang="en"] .status-section {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

html[lang="en"] .status-section .status-ready {
  font-size: 1.6rem;
}

html[lang="en"] .status-section .metric-value {
  font-family: 'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  font-size: 1.4rem;
}

html[lang="en"] .workflow-list .step-title {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

html[lang="en"] .workflow-list .step-desc {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
  font-size: 0.72rem !important;
  line-height: 1.4 !important;
}

html[lang="en"] .workflow-list {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}
</style>
