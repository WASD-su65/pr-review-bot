terraform {
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.30"
    }
  }
}

provider "kubernetes" {
  config_path    = "~/.kube/config"
  config_context = "minikube"
}

resource "kubernetes_namespace" "app" {
  metadata {
    name = "pr-review-bot-tf"
  }
}

variable "image" {
  type    = string
  default = "pr-review-bot"
}

variable "image_tag" {
  type        = string
  description = "Image tag to deploy, e.g. the git commit SHA"
}

resource "kubernetes_deployment" "app" {
  metadata {
    name      = "pr-review-bot"
    namespace = kubernetes_namespace.app.metadata[0].name
    labels    = { app = "pr-review-bot" }
  }

  spec {
    replicas = 1

    selector {
      match_labels = { app = "pr-review-bot" }
    }

    template {
      metadata {
        labels = { app = "pr-review-bot" }
      }

      spec {
        security_context {
          run_as_non_root = true
          run_as_user     = 10001
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }

        container {
          name              = "pr-review-bot"
          image             = "${var.image}:${var.image_tag}"
          image_pull_policy = "IfNotPresent"

          port {
            container_port = 8000
          }

          env {
            name = "GEMINI_API_KEY"
            value_from {
              secret_key_ref {
                name = "gemini-api"
                key  = "GEMINI_API_KEY"
              }
            }
          }

          env {
            name = "REVIEW_API_KEY"
            value_from {
              secret_key_ref {
                name = "gemini-api"
                key  = "REVIEW_API_KEY"
              }
            }
          }

          readiness_probe {
            http_get {
              path = "/health"
              port = 8000
            }
            initial_delay_seconds = 3
            period_seconds        = 5
          }

          liveness_probe {
            http_get {
              path = "/health"
              port = 8000
            }
            initial_delay_seconds = 10
            period_seconds        = 10
          }

          resources {
            requests = { cpu = "50m", memory = "128Mi" }
            limits   = { memory = "256Mi" }
          }

          security_context {
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          volume_mount {
            name       = "tmp"
            mount_path = "/tmp"
          }
        }

        volume {
          name = "tmp"
          empty_dir {}
        }
      }
    }
  }
}

resource "kubernetes_service" "app" {
  metadata {
    name      = "pr-review-bot"
    namespace = kubernetes_namespace.app.metadata[0].name
  }

  spec {
    selector = { app = "pr-review-bot" }
    type     = "ClusterIP"

    port {
      port        = 80
      target_port = 8000
    }
  }
}