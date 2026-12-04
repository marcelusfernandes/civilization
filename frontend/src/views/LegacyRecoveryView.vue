<template>
  <div class="recovery-view">
    <header class="recovery-header">
      <RouterLink :to="{ name: 'Home' }">CIVILIZATION</RouterLink>
      <LanguageSwitcher />
    </header>
    <main>
      <h1>{{ $t('legacyRecovery.title') }}</h1>
      <p v-if="projectName" class="project-name">{{ projectName }}</p>
      <p v-if="loading" role="status">{{ $t('legacyRecovery.loading') }}</p>
      <p v-if="error" role="alert" class="error">{{ $t(error) }}</p>
      <button v-if="!loading && !details" type="button" @click="load">{{ $t('legacyRecovery.retry') }}</button>
      <template v-if="details">
        <section>
          <h2>{{ $t('legacyRecovery.available') }}</h2>
          <p>{{ $t(details.source ? 'legacyRecovery.source.' + details.source : 'legacyRecovery.noSource') }}</p>
          <p v-if="details.source && !details.has_ontology">{{ $t(details.can_recover ? 'legacyRecovery.regenerate' : 'legacyRecovery.noOntology') }}</p>
          <p>{{ $t('legacyRecovery.simulations', { count: details.simulation_count }) }}</p>
          <h3>{{ $t('legacyRecovery.savedReports') }}</h3>
          <p v-if="!details.reports.length">{{ $t('legacyRecovery.noReports') }}</p>
          <ul v-else>
            <li v-for="report in details.reports" :key="report.report_id">
              <button type="button" :disabled="reportLoading" @click="openReport(report.report_id)">
                {{ report.title || report.report_id }}
              </button>
              <time v-if="report.created_at" :datetime="report.created_at">{{ report.created_at.slice(0, 10) }}</time>
            </li>
          </ul>
          <article v-if="reportText" class="report" :aria-label="$t('legacyRecovery.savedReports')">
            <button type="button" @click="reportText = ''">{{ $t('legacyRecovery.closeReport') }}</button>
            <pre>{{ reportText }}</pre>
          </article>
        </section>

        <section>
          <h2>{{ $t('legacyRecovery.localCopy') }}</h2>
          <p>{{ $t('legacyRecovery.historyLoss') }}</p>
          <p v-if="details.has_batch">{{ $t('legacyRecovery.batch') }}</p>
          <template v-if="details.copy_project_id">
            <div v-if="confirmAction === 'delete'" class="confirmation">
              <p>{{ $t('legacyRecovery.confirmDelete') }}</p>
              <button type="button" :disabled="busy" @click="rollback">{{ $t('legacyRecovery.discard') }}</button>
              <button type="button" :disabled="busy" @click="cancel">{{ $t('legacyRecovery.cancel') }}</button>
            </div>
            <div v-else class="actions">
              <RouterLink class="primary" :to="processRoute(details.copy_project_id)">{{ $t('legacyRecovery.openCopy') }}</RouterLink>
              <button type="button" @click="confirmAction = 'delete'">{{ $t('legacyRecovery.discard') }}</button>
            </div>
          </template>
          <template v-else-if="details.can_recover">
            <div v-if="confirmAction === 'create'" class="confirmation">
              <p>{{ $t('legacyRecovery.confirmCopy') }}</p>
              <button type="button" class="primary" :disabled="busy" @click="create">
                {{ $t(busy ? 'legacyRecovery.creating' : 'legacyRecovery.create') }}
              </button>
              <button type="button" :disabled="busy" @click="cancel">{{ $t('legacyRecovery.cancel') }}</button>
            </div>
            <button v-else type="button" class="primary" @click="confirmAction = 'create'">{{ $t('legacyRecovery.create') }}</button>
          </template>
        </section>
      </template>
    </main>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { createLegacyRecovery, getLegacyRecovery, getProject, rollbackLegacyRecovery } from '../api/graph'
import { getReport } from '../api/report'
import LanguageSwitcher from '../components/LanguageSwitcher.vue'

const props = defineProps({ projectId: { type: String, required: true } })
const router = useRouter()
const projectName = ref('')
const details = ref(null)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const confirmAction = ref(null)
const reportText = ref('')
const reportLoading = ref(false)

const processRoute = (id) => ({ name: 'Process', params: { projectId: id } })

const load = async () => {
  const id = props.projectId
  details.value = null
  projectName.value = ''
  reportText.value = ''
  confirmAction.value = null
  error.value = ''
  loading.value = true
  try {
    const [project, recovery] = await Promise.all([getProject(id), getLegacyRecovery(id)])
    if (id !== props.projectId) return
    projectName.value = project.data.name
    details.value = recovery.data
  } catch {
    if (id === props.projectId) error.value = 'legacyRecovery.loadFailed'
  } finally {
    if (id === props.projectId) loading.value = false
  }
}

const cancel = () => {
  confirmAction.value = null
  error.value = ''
}

const openReport = async (id) => {
  const projectId = props.projectId
  reportLoading.value = true
  reportText.value = ''
  error.value = ''
  try {
    const response = await getReport(id)
    if (projectId !== props.projectId) return
    if (!response.data.markdown_content) throw new Error()
    reportText.value = response.data.markdown_content
  } catch {
    if (projectId === props.projectId) error.value = 'legacyRecovery.reportFailed'
  } finally {
    reportLoading.value = false
  }
}

const create = async () => {
  const id = props.projectId
  busy.value = true
  error.value = ''
  try {
    const response = await createLegacyRecovery(id)
    if (id === props.projectId) await router.push(processRoute(response.data.project_id))
  } catch {
    if (id === props.projectId) error.value = 'legacyRecovery.copyFailed'
  } finally {
    busy.value = false
  }
}

const rollback = async () => {
  const id = props.projectId
  busy.value = true
  error.value = ''
  try {
    await rollbackLegacyRecovery(id, details.value.copy_project_id)
    if (id === props.projectId) await load()
  } catch {
    if (id === props.projectId) error.value = 'legacyRecovery.deleteFailed'
  } finally {
    busy.value = false
  }
}

watch(() => props.projectId, load, { immediate: true })
</script>

<style scoped>
.recovery-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 1px solid #ddd;
  padding: 16px clamp(20px, 5vw, 64px);
}

.recovery-header a {
  color: inherit;
  font-weight: 700;
  text-decoration: none;
}

main {
  width: min(760px, 100% - 40px);
  margin: 48px auto;
  font-family: 'Space Grotesk', 'Noto Sans SC', system-ui, sans-serif;
}

h1, h2, h3, p, ul { margin-bottom: 12px; }
p, pre { line-height: 1.55; }
.project-name { font-size: 1.2rem; color: #535353; }
section { border-top: 1px solid #ddd; margin-top: 28px; padding-top: 22px; }
ul { padding-inline-start: 24px; }
li { margin-block: 8px; }
time { margin-inline-start: 12px; color: #535353; }
.actions, .confirmation { margin-top: 18px; }
button, .primary {
  display: inline-block;
  background: #fff;
  color: #171717;
  border: 1px solid #171717;
  padding: 8px 12px;
  margin: 0 8px 6px 0;
  font: inherit;
  cursor: pointer;
  text-decoration: none;
}
.primary { background: #171717; color: #fff; }
button:disabled { opacity: .6; cursor: wait; }
.report { margin-block: 16px; padding: 16px; background: #f4f4f4; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; }
.error { color: #a5261e; }
</style>
