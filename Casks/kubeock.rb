cask "kubeock" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.7"
  sha256 arm:   "b8fd805acb2d9dd2e378ed964120a43a1c562f2354f2fe5b6ecceeca9d11f3c3",
         intel: "fea311fb50c82e9d4a17f61934960bc0353cbadb69cf619e3c9afa6c9ce31298"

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
