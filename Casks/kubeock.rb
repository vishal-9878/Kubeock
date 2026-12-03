cask "kubeock" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.17"
  sha256 arm:   "7c8e48dbe6ee150ea6ee0d4cab8d5fb117e9b8849d9dbe380c0b085766a581fd",
         intel: "24bc84efa996c4ee3fb9f1e8e9579ae08030b82565080ac1555a05d6dfd9a5d4"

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
