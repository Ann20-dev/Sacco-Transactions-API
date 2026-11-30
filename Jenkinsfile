// Same pipeline as .github/workflows/ci.yml, for Jenkins.
// Needs: Docker on the agent, the "SonarQube Scanner" plugin with a server named
// "SonarCloud", and credentials with IDs "sonarcloud-token" (secret text) and
// "registry-creds" (username/password for Docker Hub or GHCR).
pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
        timeout(time: 30, unit: 'MINUTES')
    }

    environment {
        REGISTRY   = 'docker.io'
        IMAGE_REPO = 'YOUR_DOCKERHUB_USER/sacco-transactions-api'
        IMAGE_TAG  = "${env.GIT_COMMIT?.take(7) ?: env.BUILD_NUMBER}"
    }

    stages {
        stage('Lint & test') {
            agent {
                docker {
                    image 'python:3.12-slim'
                    reuseNode true
                }
            }
            steps {
                sh '''
                    python -m venv .venv
                    . .venv/bin/activate
                    pip install -q -r requirements-dev.txt
                    ruff check .
                    ruff format --check .
                    pytest --junitxml=reports/junit.xml
                '''
            }
            post {
                always { junit 'reports/junit.xml' }
            }
        }

        stage('SonarCloud') {
            steps {
                withSonarQubeEnv('SonarCloud') {
                    withCredentials([string(credentialsId: 'sonarcloud-token', variable: 'SONAR_TOKEN')]) {
                        sh '''
                            docker run --rm \
                              -e SONAR_HOST_URL=https://sonarcloud.io \
                              -e SONAR_TOKEN="$SONAR_TOKEN" \
                              -v "$PWD:/usr/src" \
                              sonarsource/sonar-scanner-cli:11
                        '''
                    }
                }
            }
        }

        stage('Build image') {
            steps {
                sh 'docker build -t "$IMAGE_REPO:$IMAGE_TAG" .'
            }
        }

        stage('Trivy scan') {
            steps {
                sh '''
                    docker run --rm \
                      -v /var/run/docker.sock:/var/run/docker.sock \
                      aquasec/trivy:0.63.0 image \
                      --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 \
                      "$IMAGE_REPO:$IMAGE_TAG"
                '''
            }
        }

        stage('Push image') {
            when { branch 'main' }
            steps {
                withCredentials([usernamePassword(credentialsId: 'registry-creds',
                                                  usernameVariable: 'REG_USER',
                                                  passwordVariable: 'REG_PASS')]) {
                    sh '''
                        echo "$REG_PASS" | docker login "$REGISTRY" -u "$REG_USER" --password-stdin
                        docker tag "$IMAGE_REPO:$IMAGE_TAG" "$IMAGE_REPO:latest"
                        docker push "$IMAGE_REPO:$IMAGE_TAG"
                        docker push "$IMAGE_REPO:latest"
                    '''
                }
            }
        }
    }

    post {
        always {
            sh 'docker logout "$REGISTRY" || true'
            cleanWs()
        }
    }
}
