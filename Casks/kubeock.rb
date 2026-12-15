cask "kubeock" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.4"
  sha256 arm:   "ad23b9c065b5d09647efd5d6c76365f7d4589992b01d9fd0006bdaab523c9ca2",
         intel: "b8e9fd83aeb2c851d17f47d1c9f8c110cd580cc146a5efc0c9749e2e19715653"

  url "https://github.com/vishal-9878/Kubeock/releases/download/v#{version}/kubeock-#{version}-macos-#{arch}.pkg"
  name "Kubeock"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/Kubeock"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "kubeock-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.kubeock"],
            delete:  [
              "/Applications/kubeock.app",
              "/usr/local/bin/kubeock",
              "/usr/local/bin/kubeock-ui",
              "/usr/local/lib/kubeock",
            ]

  zap trash: [
    "~/.cache/kubeock",
    "~/.config/kubeock",
  ]
end
