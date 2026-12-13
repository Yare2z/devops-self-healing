pipeline {
    agent { label 'built-in' }
    options {
        disableConcurrentBuilds()
        timeout(time: 5, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '30'))
    }
    parameters {
        choice(name: 'MODE', choices: ['SETUP', 'CHECK', 'STOP', 'HANG', 'LIMIT', 'REPAIR'],
               description: 'LIMIT leaves HTTP 503 and fails by design. Then run REPAIR.')
    }
    stages {
        stage('Source') {
            steps {
                sh 'mkdir -p evidence && git rev-parse HEAD > evidence/commit.txt'
                sh 'cat evidence/commit.txt'
                script { currentBuild.description = params.MODE }
            }
        }
        stage('Tests') {
            steps {
                sh '''#!/bin/bash
                    set -euo pipefail
                    python3 -m unittest -v 2>&1 | tee evidence/tests.txt
                '''
            }
        }
        stage('Image') {
            when { expression { params.MODE == 'SETUP' } }
            steps { sh 'docker build -t stock07:lab .' }
        }
        stage('Scenario') {
            steps {
                sh '''#!/bin/bash
                    set -euo pipefail
                    python3 -u lab.py "$MODE" 2>&1 | tee evidence/run.txt
                '''
            }
        }
        stage('Verify') {
            steps {
                sh '''set -eu
                    curl --noproxy '*' -fsS --max-time 3 http://127.0.0.1:18087/health -o evidence/health.json
                    curl --noproxy '*' -fsS --max-time 3 http://127.0.0.1:18087/stock -o evidence/stock.json
                    cat evidence/health.json
                    echo
                    cat evidence/stock.json
                '''
            }
        }
    }
    post {
        always {
            archiveArtifacts artifacts: 'evidence/*', allowEmptyArchive: true, fingerprint: true
        }
        cleanup { deleteDir() }
    }
}
