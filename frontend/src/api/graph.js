import service from './index'

/**
 * Generate the ontology from source material and the simulation requirement
 * @param {FormData} formData - simulation_requirement and either files or source_text
 * @returns {Promise}
 */
export function generateOntology(formData) {
  return service({
    url: '/api/graph/ontology/generate',
    method: 'post',
    data: formData,
    headers: {
      'Content-Type': 'multipart/form-data'
    }
  })
}

/**
 * Build the graph
 * @param {Object} data - Graph build parameters, including project_id and graph_name
 * @returns {Promise}
 */
export function buildGraph(data) {
  return service({
    url: '/api/graph/build',
    method: 'post',
    data
  })
}

/**
 * Check task status
 * @param {String} taskId - Task ID
 * @returns {Promise}
 */
export function getTaskStatus(taskId) {
  return service({
    url: `/api/graph/task/${taskId}`,
    method: 'get'
  })
}

/**
 * Get graph data
 * @param {String} graphId - Graph ID
 * @returns {Promise}
 */
export function getGraphData(graphId) {
  return service({
    url: `/api/graph/data/${graphId}`,
    method: 'get'
  })
}

/**
 * Get project information
 * @param {String} projectId - Project ID
 * @returns {Promise}
 */
export function getProject(projectId) {
  return service({
    url: `/api/graph/project/${projectId}`,
    method: 'get'
  })
}

export const listLegacyProjects = () => service.get('/api/graph/project/legacy')

export const getLegacyRecovery = (projectId) =>
  service.get('/api/graph/project/' + encodeURIComponent(projectId) + '/recovery')

export const createLegacyRecovery = (projectId) =>
  service.post('/api/graph/project/' + encodeURIComponent(projectId) + '/recovery', { confirm: true })

export const rollbackLegacyRecovery = (projectId, copyId) =>
  service.delete('/api/graph/project/' + encodeURIComponent(projectId) + '/recovery/' + encodeURIComponent(copyId))
