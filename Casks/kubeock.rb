cask "kubeock" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.3"
  sha256 arm:   "1471efffd8d1ea14e86b5d920281f913231ba17875369130277de316297e06b3",
         intel: "f358f6783d66ab6a8ccb7f88e4b49105062413b632e947b2e3d7bf8379bd263c"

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
