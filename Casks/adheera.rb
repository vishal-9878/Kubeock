cask "adheera" do
  arch arm: "arm64", intel: "x86_64"

  version "0.6.7"
  sha256 arm:   "6b9ef47ad0a8cab5cf5b367267861c46b2dc955ba8b13ea3de04fec0c075e383",
         intel: "cf4c33ff2abd638b5898f8e44547bbedbf236116215ddf486de59cdb5b9609df"

  url "https://github.com/vishal-9878/adheera/releases/download/v#{version}/adheera-#{version}-macos-#{arch}.pkg"
  name "Adheera"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/adheera"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "adheera-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
              "/Applications/adheera.app",
              "/usr/local/bin/adheera",
              "/usr/local/bin/adheera-ui",
              "/usr/local/lib/adheera",
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
