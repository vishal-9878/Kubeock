cask "kubeock" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.1"
  sha256 arm:   "3c2ac5faed8e11f27ae904abc3378cd0388c986c71673a80e394e048892e5e36",
         intel: "1780ef9f5d608738520ce7d5789ac59cf2d27d7cb3ae43d62997d3fa258a8d58"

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
