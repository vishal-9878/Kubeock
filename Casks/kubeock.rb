cask "kubeock" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.6"
  sha256 arm:   "9c3f2cc3e83813289e3141c3225bdce82be5828fe4a6a523580fea99a2099cc6",
         intel: "25bfa914c2900a9138337bf356346228a130ddb51abbf5aa4d17cee32c9ad159"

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
