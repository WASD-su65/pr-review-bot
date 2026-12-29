variable "image" {
  type        = string
  default     = "pr-review-bot"
  description = "Image name loaded into minikube"
}

variable "image_tag" {
  type        = string
  description = "Image tag to deploy, e.g. the git commit SHA"
}